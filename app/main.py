"""
Punto de entrada principal de la API WhatsApp Bot.
Inicializa FastAPI, middleware, routers y tareas de fondo.
"""
import asyncio
import logging
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

from app.models.database import create_tables
from app.routers import webhook, citas, clientes, inventario, contabilidad, agenda, promociones, quejas

# Configurar logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

# Rate limiter global (por IP)
limiter = Limiter(key_func=get_remote_address)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Ciclo de vida de la aplicación.
    Se ejecuta al iniciar y al apagar el servidor.
    """
    # ---- INICIO ----
    logger.info("Iniciando WhatsApp Bot API...")

    # Crear tablas en la base de datos
    try:
        await create_tables()
        logger.info("Tablas de base de datos verificadas/creadas")
    except Exception as e:
        logger.error(f"Error al crear tablas: {e}")

    # Crear directorio para archivos estáticos (facturas PDF)
    os.makedirs("static/facturas", exist_ok=True)
    os.makedirs("static/reportes", exist_ok=True)

    # Iniciar tarea de marketing automático en background
    from app.services.marketing import tarea_marketing_automatico
    tarea = asyncio.create_task(tarea_marketing_automatico())
    logger.info("Tarea de marketing automático iniciada en background")

    yield

    # ---- CIERRE ----
    logger.info("Apagando WhatsApp Bot API...")
    tarea.cancel()
    try:
        await tarea
    except asyncio.CancelledError:
        pass


# ==================== CREAR APLICACIÓN ====================

app = FastAPI(
    title="WhatsApp Bot API",
    description=(
        "API REST completa para bot empresarial de WhatsApp con IA.\n\n"
        "Incluye: agendamiento de citas, gestión de clientes, inventario, "
        "contabilidad, marketing automatizado y reportes con voz."
    ),
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# ==================== MIDDLEWARE ====================

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # En producción, especificar dominios permitidos
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Rate Limiting
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)


# Middleware de logging de requests
@app.middleware("http")
async def log_requests(request: Request, call_next):
    """Registra cada request entrante con su duración"""
    import time
    inicio = time.time()
    response = await call_next(request)
    duracion = time.time() - inicio
    logger.info(
        f"{request.method} {request.url.path} [{response.status_code}] ({duracion:.3f}s)"
    )
    return response


# ==================== ARCHIVOS ESTÁTICOS ====================
# Para servir facturas y reportes PDF generados

try:
    app.mount("/static", StaticFiles(directory="static"), name="static")
except Exception:
    pass  # El directorio puede no existir en el primer inicio


# ==================== RUTAS PRINCIPALES ====================

app.include_router(webhook.router, prefix="/webhook", tags=["📱 Webhook WhatsApp"])
app.include_router(clientes.router, prefix="/clientes", tags=["👥 Clientes"])
app.include_router(citas.router, prefix="/citas", tags=["📅 Citas"])
app.include_router(inventario.router, prefix="/inventario", tags=["📦 Inventario"])
app.include_router(contabilidad.router, prefix="/contabilidad", tags=["💰 Contabilidad"])
app.include_router(agenda.router, prefix="/agenda", tags=["🗓️ Agenda y Empleados"])
app.include_router(promociones.router, prefix="/promociones", tags=["📣 Promociones"])
app.include_router(quejas.router, prefix="/quejas", tags=["🚨 Quejas"])


# ==================== ENDPOINTS BASE ====================

@app.get("/", tags=["Sistema"])
async def raiz():
    """Endpoint raíz de la API"""
    return {
        "nombre": "WhatsApp Bot API",
        "version": "1.0.0",
        "estado": "activo",
        "documentacion": "/docs",
        "health": "/health",
    }


@app.get("/health", tags=["Sistema"])
async def health_check():
    """Health check para Render.com y monitoreo"""
    from app.models.database import engine
    try:
        async with engine.connect() as conn:
            await conn.execute(__import__("sqlalchemy").text("SELECT 1"))
        db_estado = "conectado"
    except Exception as e:
        db_estado = f"error: {str(e)}"

    return {
        "estado": "ok",
        "base_datos": db_estado,
        "timestamp": __import__("datetime").datetime.utcnow().isoformat(),
    }


@app.get("/pago-exitoso", tags=["Sistema"])
async def pago_exitoso(session_id: str = None):
    """Página de confirmación después de un pago exitoso de Stripe"""
    return {"mensaje": "¡Pago procesado exitosamente! Gracias por tu preferencia.", "session_id": session_id}


@app.get("/pago-cancelado", tags=["Sistema"])
async def pago_cancelado():
    """Página cuando el usuario cancela el pago de Stripe"""
    return {"mensaje": "El pago fue cancelado. Escríbenos si necesitas ayuda."}


# ==================== MANEJO DE ERRORES ====================

@app.exception_handler(404)
async def not_found_handler(request: Request, exc):
    return JSONResponse(status_code=404, content={"error": "Recurso no encontrado", "ruta": str(request.url.path)})


@app.exception_handler(500)
async def internal_error_handler(request: Request, exc):
    logger.error(f"Error interno en {request.url.path}: {exc}")
    return JSONResponse(status_code=500, content={"error": "Error interno del servidor"})
