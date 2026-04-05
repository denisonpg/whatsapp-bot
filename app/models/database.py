"""
Configuración de la base de datos con SQLAlchemy async + Supabase/PostgreSQL
"""
import os
from datetime import datetime
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, relationship
from sqlalchemy import (
    Column, Integer, String, Float, Boolean, DateTime,
    Text, ForeignKey, JSON, Enum as SAEnum
)
import enum
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+asyncpg://postgres:password@localhost:5432/whatsapp_bot")

# Motor async de SQLAlchemy
engine = create_async_engine(
    DATABASE_URL,
    echo=False,  # Cambiar a True para debug
    pool_size=10,
    max_overflow=20,
    pool_pre_ping=True,
)

# Fábrica de sesiones async
AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    """Clase base para todos los modelos"""
    pass


# ==================== ENUMS ====================

class EstadoCita(str, enum.Enum):
    PENDIENTE = "pendiente"
    CONFIRMADA = "confirmada"
    CANCELADA = "cancelada"
    COMPLETADA = "completada"
    EN_ESPERA = "en_espera"


class EstadoPago(str, enum.Enum):
    PENDIENTE = "pendiente"
    PAGADO = "pagado"
    FALLIDO = "fallido"
    REEMBOLSADO = "reembolsado"


class MetodoPago(str, enum.Enum):
    EFECTIVO = "efectivo"
    TARJETA = "tarjeta"
    TRANSFERENCIA = "transferencia"
    STRIPE = "stripe"


class TipoMarketing(str, enum.Enum):
    INACTIVO = "inactivo"
    CUMPLEANOS = "cumpleanos"
    ENCUESTA = "encuesta"
    REFERIDO = "referido"
    PROMOCION = "promocion"
    RECORDATORIO = "recordatorio"


class RolMensaje(str, enum.Enum):
    USUARIO = "usuario"
    ASISTENTE = "asistente"


# ==================== MODELOS ====================

class Cliente(Base):
    """Tabla de clientes"""
    __tablename__ = "clientes"

    id = Column(Integer, primary_key=True, index=True)
    nombre = Column(String(200), nullable=False)
    telefono = Column(String(20), unique=True, nullable=False, index=True)
    email = Column(String(200), nullable=True)
    idioma = Column(String(10), default="es")  # es, en, pt
    cumpleanos = Column(DateTime, nullable=True)
    fecha_registro = Column(DateTime, default=datetime.utcnow)
    ultima_visita = Column(DateTime, nullable=True)
    referido_por = Column(Integer, ForeignKey("clientes.id"), nullable=True)
    codigo_referido = Column(String(20), unique=True, nullable=True)
    descuentos_acumulados = Column(Float, default=0.0)
    activo = Column(Boolean, default=True)
    notas = Column(Text, nullable=True)

    # Relaciones
    conversaciones = relationship("Conversacion", back_populates="cliente", cascade="all, delete-orphan")
    citas = relationship("Cita", back_populates="cliente", foreign_keys="Cita.cliente_id")
    pagos = relationship("Pago", back_populates="cliente")
    campanas_marketing = relationship("Marketing", back_populates="cliente")
    referidos = relationship("Cliente", foreign_keys=[referido_por])


class Conversacion(Base):
    """Historial de conversaciones por cliente"""
    __tablename__ = "conversaciones"

    id = Column(Integer, primary_key=True, index=True)
    cliente_id = Column(Integer, ForeignKey("clientes.id"), nullable=False, index=True)
    mensaje = Column(Text, nullable=False)
    rol = Column(SAEnum(RolMensaje), nullable=False)
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)
    metadata_json = Column(JSON, nullable=True)  # datos extra del mensaje

    # Relaciones
    cliente = relationship("Cliente", back_populates="conversaciones")


class Empleado(Base):
    """Tabla de empleados"""
    __tablename__ = "empleados"

    id = Column(Integer, primary_key=True, index=True)
    nombre = Column(String(200), nullable=False)
    telefono = Column(String(20), unique=True, nullable=False)
    especialidad = Column(String(200), nullable=True)
    activo = Column(Boolean, default=True)
    porcentaje_comision = Column(Float, default=0.0)  # % de comisión
    horario_json = Column(JSON, nullable=True)  # {"lunes": ["09:00", "18:00"], ...}
    fecha_ingreso = Column(DateTime, default=datetime.utcnow)

    # Relaciones
    citas = relationship("Cita", back_populates="empleado")
    comisiones = relationship("Comision", back_populates="empleado")


class Inventario(Base):
    """Tabla de productos/servicios"""
    __tablename__ = "inventario"

    id = Column(Integer, primary_key=True, index=True)
    nombre = Column(String(300), nullable=False)
    descripcion = Column(Text, nullable=True)
    precio = Column(Float, nullable=False)
    stock = Column(Integer, default=0)  # -1 = servicio sin stock
    stock_minimo = Column(Integer, default=5)
    categoria = Column(String(100), nullable=True)
    activo = Column(Boolean, default=True)
    duracion_minutos = Column(Integer, default=60)  # para servicios
    imagen_url = Column(String(500), nullable=True)
    fecha_creacion = Column(DateTime, default=datetime.utcnow)

    # Relaciones
    citas = relationship("Cita", back_populates="servicio")


class Cita(Base):
    """Tabla de citas"""
    __tablename__ = "citas"

    id = Column(Integer, primary_key=True, index=True)
    cliente_id = Column(Integer, ForeignKey("clientes.id"), nullable=False, index=True)
    empleado_id = Column(Integer, ForeignKey("empleados.id"), nullable=True)
    servicio_id = Column(Integer, ForeignKey("inventario.id"), nullable=True)
    fecha = Column(DateTime, nullable=False, index=True)
    hora = Column(String(10), nullable=False)  # "09:00"
    estado = Column(SAEnum(EstadoCita), default=EstadoCita.PENDIENTE)
    google_event_id = Column(String(200), nullable=True)
    calificacion = Column(Integer, nullable=True)  # 1-5
    notas = Column(Text, nullable=True)
    recordatorio_enviado = Column(Boolean, default=False)
    encuesta_enviada = Column(Boolean, default=False)
    fecha_creacion = Column(DateTime, default=datetime.utcnow)

    # Relaciones
    cliente = relationship("Cliente", back_populates="citas", foreign_keys=[cliente_id])
    empleado = relationship("Empleado", back_populates="citas")
    servicio = relationship("Inventario", back_populates="citas")
    pagos = relationship("Pago", back_populates="cita")


class Pago(Base):
    """Tabla de pagos"""
    __tablename__ = "pagos"

    id = Column(Integer, primary_key=True, index=True)
    cliente_id = Column(Integer, ForeignKey("clientes.id"), nullable=False)
    cita_id = Column(Integer, ForeignKey("citas.id"), nullable=True)
    monto = Column(Float, nullable=False)
    metodo = Column(SAEnum(MetodoPago), nullable=True)
    stripe_link = Column(String(500), nullable=True)
    stripe_payment_intent = Column(String(200), nullable=True)
    factura_pdf = Column(String(500), nullable=True)  # URL al PDF
    fecha = Column(DateTime, default=datetime.utcnow)
    estado = Column(SAEnum(EstadoPago), default=EstadoPago.PENDIENTE)
    concepto = Column(String(300), nullable=True)
    factura_enviada = Column(Boolean, default=False)

    # Relaciones
    cliente = relationship("Cliente", back_populates="pagos")
    cita = relationship("Cita", back_populates="pagos")
    comision = relationship("Comision", back_populates="pago", uselist=False)


class Comision(Base):
    """Tabla de comisiones por empleado"""
    __tablename__ = "comisiones"

    id = Column(Integer, primary_key=True, index=True)
    empleado_id = Column(Integer, ForeignKey("empleados.id"), nullable=False)
    pago_id = Column(Integer, ForeignKey("pagos.id"), nullable=False)
    porcentaje = Column(Float, nullable=False)
    monto = Column(Float, nullable=False)
    fecha = Column(DateTime, default=datetime.utcnow)
    pagada = Column(Boolean, default=False)

    # Relaciones
    empleado = relationship("Empleado", back_populates="comisiones")
    pago = relationship("Pago", back_populates="comision")


class Marketing(Base):
    """Tabla de campañas de marketing enviadas"""
    __tablename__ = "marketing"

    id = Column(Integer, primary_key=True, index=True)
    tipo = Column(SAEnum(TipoMarketing), nullable=False)
    cliente_id = Column(Integer, ForeignKey("clientes.id"), nullable=False)
    fecha_envio = Column(DateTime, default=datetime.utcnow)
    resultado = Column(String(200), nullable=True)  # "enviado", "error", "respondido"
    mensaje = Column(Text, nullable=True)
    datos_extra = Column(JSON, nullable=True)

    # Relaciones
    cliente = relationship("Cliente", back_populates="campanas_marketing")


class Configuracion(Base):
    """Configuración general del negocio"""
    __tablename__ = "configuracion"

    id = Column(Integer, primary_key=True, index=True)
    nombre_negocio = Column(String(200), nullable=False, default="Mi Negocio")
    telefono_dueno = Column(String(20), nullable=True)
    horarios_json = Column(JSON, nullable=True)
    servicios_descripcion = Column(Text, nullable=True)
    descuentos_json = Column(JSON, nullable=True)
    mensaje_bienvenida = Column(Text, nullable=True)
    activo = Column(Boolean, default=True)
    configuracion_extra = Column(JSON, nullable=True)
    actualizado_en = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ListaEspera(Base):
    """Lista de espera para citas sin disponibilidad"""
    __tablename__ = "lista_espera"

    id = Column(Integer, primary_key=True, index=True)
    cliente_id = Column(Integer, ForeignKey("clientes.id"), nullable=False)
    servicio_id = Column(Integer, ForeignKey("inventario.id"), nullable=True)
    empleado_id = Column(Integer, ForeignKey("empleados.id"), nullable=True)
    fecha_preferida = Column(DateTime, nullable=True)
    fecha_solicitud = Column(DateTime, default=datetime.utcnow)
    notificado = Column(Boolean, default=False)
    activo = Column(Boolean, default=True)

    # Relaciones
    cliente = relationship("Cliente")
    servicio = relationship("Inventario")
    empleado = relationship("Empleado")


class AsistenciaEmpleado(Base):
    """Control de asistencia de empleados"""
    __tablename__ = "asistencia_empleados"

    id = Column(Integer, primary_key=True, index=True)
    empleado_id = Column(Integer, ForeignKey("empleados.id"), nullable=False)
    fecha = Column(DateTime, nullable=False)
    hora_entrada = Column(DateTime, nullable=True)
    hora_salida = Column(DateTime, nullable=True)
    tipo = Column(String(50), default="presente")  # presente, ausente, tardanza

    # Relaciones
    empleado = relationship("Empleado")


class Promocion(Base):
    """Promociones programables por fecha"""
    __tablename__ = "promociones"

    id = Column(Integer, primary_key=True, index=True)
    nombre = Column(String(200), nullable=False)
    mensaje = Column(Text, nullable=False)
    fecha_envio = Column(DateTime, nullable=False, index=True)  # cuándo se envía
    activa = Column(Boolean, default=True)
    enviada = Column(Boolean, default=False)
    total_enviados = Column(Integer, default=0)
    clientes_ids = Column(JSON, nullable=True)   # None = todos los clientes activos
    descuento_codigo = Column(String(30), nullable=True)
    descuento_porcentaje = Column(Float, nullable=True)
    fecha_creacion = Column(DateTime, default=datetime.utcnow)


class Queja(Base):
    """Registro de quejas y feedback negativo"""
    __tablename__ = "quejas"

    id = Column(Integer, primary_key=True, index=True)
    cliente_id = Column(Integer, ForeignKey("clientes.id"), nullable=False)
    descripcion = Column(Text, nullable=False)
    estado = Column(String(50), default="abierta")  # abierta, en_proceso, resuelta
    fecha = Column(DateTime, default=datetime.utcnow)
    resuelta_en = Column(DateTime, nullable=True)
    notas_internas = Column(Text, nullable=True)

    # Relaciones
    cliente = relationship("Cliente")


# ==================== FUNCIONES DE BD ====================

async def get_db():
    """Dependencia de FastAPI para obtener sesión de base de datos"""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def create_tables():
    """Crear todas las tablas en la base de datos"""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Insertar configuración por defecto si no existe
    async with AsyncSessionLocal() as session:
        from sqlalchemy import select
        resultado = await session.execute(select(Configuracion).limit(1))
        config = resultado.scalar_one_or_none()
        if not config:
            config_default = Configuracion(
                nombre_negocio=os.getenv("NOMBRE_NEGOCIO", "Mi Negocio"),
                telefono_dueno=os.getenv("TELEFONO_DUENO", ""),
                horarios_json={
                    "lunes": {"apertura": "09:00", "cierre": "18:00", "activo": True},
                    "martes": {"apertura": "09:00", "cierre": "18:00", "activo": True},
                    "miercoles": {"apertura": "09:00", "cierre": "18:00", "activo": True},
                    "jueves": {"apertura": "09:00", "cierre": "18:00", "activo": True},
                    "viernes": {"apertura": "09:00", "cierre": "18:00", "activo": True},
                    "sabado": {"apertura": "09:00", "cierre": "14:00", "activo": True},
                    "domingo": {"apertura": "00:00", "cierre": "00:00", "activo": False},
                },
                mensaje_bienvenida="¡Hola! Soy Nova, tu asistente virtual. ¿En qué puedo ayudarte hoy?",
                descuentos_json={"referido": 10, "cumpleanos": 15},
            )
            session.add(config_default)
            await session.commit()
