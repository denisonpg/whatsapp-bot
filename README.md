# WhatsApp Bot API

API REST completa en Python/FastAPI para un bot empresarial de WhatsApp con inteligencia artificial, gestión de citas, inventario, contabilidad y marketing automatizado.

## Tabla de contenidos

- [Características](#características)
- [Requisitos previos](#requisitos-previos)
- [Instalación local](#instalación-local)
- [Configuración de servicios](#configuración-de-servicios)
  - [Meta WhatsApp Business API](#1-meta-whatsapp-business-api)
  - [Supabase (Base de datos)](#2-supabase-base-de-datos)
  - [Anthropic Claude AI](#3-anthropic-claude-ai)
  - [ElevenLabs (Voz)](#4-elevenlabs-voz)
  - [Stripe (Pagos)](#5-stripe-pagos)
  - [Google Calendar](#6-google-calendar)
- [Deploy en Render.com](#deploy-en-rendercom)
- [Endpoints de la API](#endpoints-de-la-api)
- [Estructura del proyecto](#estructura-del-proyecto)

---

## Características

- **Bot de WhatsApp con IA**: Claude AI (Sonnet) detecta intenciones y responde en español, inglés y portugués
- **Voz real femenina**: ElevenLabs genera respuestas de audio cuando el cliente lo solicita
- **Agendamiento inteligente**: Verifica disponibilidad, sincroniza con Google Calendar, lista de espera
- **Recordatorios automáticos**: 24h antes de la cita por WhatsApp
- **Gestión de clientes**: CRU completo, historial de conversaciones, seguimiento de inactivos
- **Inventario**: Control de stock, alertas automáticas, catálogo para la IA
- **Pagos con Stripe**: Links de pago, facturas PDF automáticas, comisiones por empleado
- **Marketing automático**: Cumpleaños con descuento, seguimiento de inactivos, encuestas, referidos
- **Reportes**: Diario/semanal/mensual en PDF + reporte de voz los lunes
- **Multi-empleado**: Agenda individual, notificaciones, control de asistencia

---

## Requisitos previos

- Python 3.11+
- Cuenta de Meta Business con app verificada
- Cuenta de Supabase (plan gratuito funciona)
- Cuenta de Anthropic (API Key)
- Cuenta de ElevenLabs (plan gratuito da 10,000 chars/mes)
- Cuenta de Stripe
- Proyecto en Google Cloud Console

---

## Instalación local

```bash
# 1. Clonar o copiar el proyecto
cd whatsapp-bot-api

# 2. Crear entorno virtual
python -m venv venv
source venv/bin/activate    # Linux/Mac
venv\Scripts\activate       # Windows

# 3. Instalar dependencias
pip install -r requirements.txt

# 4. Copiar y completar variables de entorno
cp .env.example .env
# Editar .env con tus credenciales

# 5. Iniciar el servidor
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

La documentación interactiva estará en: `http://localhost:8000/docs`

---

## Configuración de servicios

### 1. Meta WhatsApp Business API

**Paso 1**: Crea una cuenta en [Meta for Developers](https://developers.facebook.com)

**Paso 2**: Crea una nueva aplicación tipo "Business"

**Paso 3**: Agrega el producto "WhatsApp"

**Paso 4**: En "API Setup":
- Copia el **Phone Number ID** → `META_PHONE_NUMBER_ID`
- Genera un **Temporary Access Token** → `META_WHATSAPP_TOKEN`
- Para producción, genera un token permanente via System User en Business Manager

**Paso 5**: Configurar el Webhook:
- URL: `https://tu-dominio.onrender.com/webhook`
- Verify Token: cualquier string secreto → `META_VERIFY_TOKEN`
- Campos a suscribir: `messages`

**Paso 6**: Obtener el App Secret:
- En Configuración de la App → Básico → App Secret → `META_APP_SECRET`

**Notas importantes**:
- En modo desarrollo, solo puedes enviar mensajes a números verificados en la app
- Para producción necesitas que Meta apruebe tu número de teléfono empresarial
- Los mensajes outbound (templates) requieren aprobación previa de Meta

---

### 2. Supabase (Base de datos)

**Paso 1**: Crea una cuenta en [supabase.com](https://supabase.com)

**Paso 2**: Crea un nuevo proyecto

**Paso 3**: Ve a Settings → Database y copia:
- **Connection string** (Transaction mode): `DATABASE_URL`
  - Formato: `postgresql+asyncpg://postgres:[PASSWORD]@db.[PROJECT_REF].supabase.co:5432/postgres`

**Paso 4**: Ve a Settings → API y copia:
- **Project URL** → `SUPABASE_URL`
- **anon public** key → `SUPABASE_KEY`

**Notas**:
- Las tablas se crean automáticamente al iniciar la API
- El plan gratuito de Supabase es suficiente para comenzar
- Activa "Database Webhooks" si quieres reaccionar a cambios en tiempo real

---

### 3. Anthropic Claude AI

**Paso 1**: Crea cuenta en [console.anthropic.com](https://console.anthropic.com)

**Paso 2**: Ve a API Keys → Create Key

**Paso 3**: Copia la clave → `ANTHROPIC_API_KEY`

**Notas**:
- El modelo usado es `claude-sonnet-4-20250514` (configurable en `services/claude_ai.py`)
- Costo aproximado: ~$0.003 por mensaje según longitud

---

### 4. ElevenLabs (Voz)

**Paso 1**: Crea cuenta en [elevenlabs.io](https://elevenlabs.io)

**Paso 2**: Ve a Profile → API Key → `ELEVENLABS_API_KEY`

**Paso 3**: Elige una voz femenina:
- Ve a Voice Library
- La voz **Rachel** (ID: `EXAVITQu4vr4xnSDxMaL`) es multilingüe y está preconfigurada
- O elige otra y copia su ID → `ELEVENLABS_VOICE_ID`

**Notas**:
- El plan gratuito da 10,000 caracteres/mes
- Si ElevenLabs falla, el bot automáticamente responde con texto
- El modelo `eleven_multilingual_v2` soporta español, inglés y portugués

---

### 5. Stripe (Pagos)

**Paso 1**: Crea cuenta en [stripe.com](https://stripe.com)

**Paso 2**: En el Dashboard (modo Test primero):
- Developers → API Keys:
  - **Secret key** → `STRIPE_SECRET_KEY`
  - **Publishable key** → `STRIPE_PUBLIC_KEY`

**Paso 3**: Configurar Webhook de Stripe:
- Developers → Webhooks → Add endpoint
- URL: `https://tu-dominio.onrender.com/contabilidad/stripe-webhook`
- Eventos a escuchar: `checkout.session.completed`, `payment_intent.payment_failed`
- Copia el **Signing secret** → `STRIPE_WEBHOOK_SECRET`

**Paso 4**: Para producción, activa tu cuenta y usa las claves Live

**Notas**:
- En modo Test usa la tarjeta `4242 4242 4242 4242` para probar pagos
- Los payments links de Stripe son directamente compartibles por WhatsApp

---

### 6. Google Calendar

**Paso 1**: Ve a [Google Cloud Console](https://console.cloud.google.com)

**Paso 2**: Crea un proyecto nuevo o usa uno existente

**Paso 3**: Habilita la API:
- APIs y Servicios → Biblioteca → Google Calendar API → Habilitar

**Paso 4**: Crear credenciales OAuth2:
- Credenciales → Crear credenciales → ID de cliente OAuth
- Tipo: Aplicación web
- URIs de redireccionamiento: `http://localhost:8000/auth/callback`
- Descarga el JSON y extrae:
  - `client_id` → `GOOGLE_CLIENT_ID`
  - `client_secret` → `GOOGLE_CLIENT_SECRET`

**Paso 5**: Obtener Refresh Token (una sola vez):

```python
# Ejecuta este script una sola vez para obtener el refresh token
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ['https://www.googleapis.com/auth/calendar']
flow = InstalledAppFlow.from_client_secrets_file('credentials.json', SCOPES)
creds = flow.run_local_server(port=8080)
print("REFRESH TOKEN:", creds.refresh_token)
```

Copia el resultado → `GOOGLE_REFRESH_TOKEN`

**Paso 6**: ID del calendario:
- Ve a Google Calendar → Configuración del calendario → Integrar calendario
- Copia el **Calendar ID** → `GOOGLE_CALENDAR_ID` (o usa "primary")

**Notas**:
- Si Google Calendar falla, las citas se guardan igualmente en la BD
- Los eventos creados aparecerán en el calendario configurado
- Para calendarios de empleados, necesitarás un ID por empleado

---

## Deploy en Render.com

**Paso 1**: Sube el código a GitHub

**Paso 2**: Crea cuenta en [render.com](https://render.com)

**Paso 3**: Nuevo servicio → Web Service

**Paso 4**: Conecta tu repositorio de GitHub

**Paso 5**: Configura el servicio:
```
Name: whatsapp-bot-api
Environment: Python 3
Build Command: pip install -r requirements.txt
Start Command: uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

**Paso 6**: Variables de entorno:
- Agrega todas las variables del archivo `.env.example` con sus valores reales

**Paso 7**: Plan:
- **Free**: tiene cold starts (puede tardar 30s en despertar)
- **Starter ($7/mes)**: siempre activo, recomendado para producción

**Paso 8**: Una vez deployado, actualiza la URL del webhook en Meta con la URL de Render

**Archivo render.yaml (opcional)**:
```yaml
services:
  - type: web
    name: whatsapp-bot-api
    env: python
    buildCommand: pip install -r requirements.txt
    startCommand: uvicorn app.main:app --host 0.0.0.0 --port $PORT
    envVars:
      - key: PYTHON_VERSION
        value: 3.11.0
```

---

## Endpoints de la API

### Webhook
| Método | Ruta | Descripción |
|--------|------|-------------|
| GET | `/webhook` | Verificación del webhook con Meta |
| POST | `/webhook` | Recibir mensajes entrantes |

### Clientes
| Método | Ruta | Descripción |
|--------|------|-------------|
| POST | `/clientes` | Crear cliente |
| GET | `/clientes` | Listar clientes |
| GET | `/clientes/{id}` | Obtener cliente |
| PATCH | `/clientes/{id}` | Actualizar cliente |
| DELETE | `/clientes/{id}` | Desactivar cliente |
| GET | `/clientes/{id}/historial` | Historial de conversaciones |
| GET | `/clientes/{id}/citas` | Citas del cliente |
| GET | `/clientes/inactivos` | Clientes sin visita en X días |
| GET | `/clientes/cumpleanos-hoy` | Cumpleaños del día |

### Citas
| Método | Ruta | Descripción |
|--------|------|-------------|
| POST | `/citas` | Crear cita |
| GET | `/citas` | Listar citas con filtros |
| GET | `/citas/hoy` | Agenda del día |
| POST | `/citas/verificar-disponibilidad` | Verificar horario |
| GET | `/citas/{id}` | Obtener cita |
| PATCH | `/citas/{id}` | Actualizar cita |
| DELETE | `/citas/{id}` | Cancelar cita |
| POST | `/citas/{id}/completar` | Marcar completada + encuesta |
| POST | `/citas/lista-espera` | Agregar a lista de espera |
| GET | `/citas/lista-espera/pendientes` | Ver lista de espera |

### Inventario
| Método | Ruta | Descripción |
|--------|------|-------------|
| POST | `/inventario` | Crear producto/servicio |
| GET | `/inventario` | Listar inventario |
| GET | `/inventario/{id}` | Obtener producto |
| PATCH | `/inventario/{id}` | Actualizar producto |
| DELETE | `/inventario/{id}` | Desactivar producto |
| POST | `/inventario/{id}/stock` | Ajustar stock |
| GET | `/inventario/stock-bajo` | Productos con stock bajo |
| POST | `/inventario/alertar-stock` | Enviar alerta de stock al dueño |
| GET | `/inventario/reporte-pdf` | Descargar reporte PDF |

### Contabilidad
| Método | Ruta | Descripción |
|--------|------|-------------|
| POST | `/contabilidad` | Registrar pago |
| GET | `/contabilidad` | Listar pagos |
| GET | `/contabilidad/pendientes` | Pagos pendientes |
| POST | `/contabilidad/recordatorio-pagos` | Enviar recordatorios |
| POST | `/contabilidad/stripe-webhook` | Webhook de Stripe |
| POST | `/contabilidad/{id}/reembolsar` | Reembolsar pago |
| GET | `/contabilidad/reportes/diario` | Reporte diario |
| GET | `/contabilidad/reportes/semanal` | Reporte semanal (audio + PDF) |
| GET | `/contabilidad/reportes/mensual` | Reporte mensual |
| GET | `/contabilidad/comisiones/{empleado_id}` | Comisiones del empleado |

### Agenda y Empleados
| Método | Ruta | Descripción |
|--------|------|-------------|
| GET | `/agenda/dia` | Vista del día |
| GET | `/agenda/semana` | Vista de la semana |
| POST | `/agenda/empleados` | Crear empleado |
| GET | `/agenda/empleados` | Listar empleados |
| PATCH | `/agenda/empleados/{id}` | Actualizar empleado |
| GET | `/agenda/empleados/{id}/agenda` | Agenda del empleado |
| POST | `/agenda/empleados/asistencia/entrada` | Registrar entrada |
| POST | `/agenda/empleados/asistencia/salida` | Registrar salida |
| POST | `/agenda/marketing/ejecutar-inactivos` | Campaña inactivos |
| POST | `/agenda/marketing/ejecutar-cumpleanos` | Campaña cumpleaños |
| GET | `/agenda/ranking-clientes` | Ranking de mejores clientes |
| GET | `/agenda/configuracion` | Ver configuración |
| PATCH | `/agenda/configuracion` | Actualizar configuración |

---

## Estructura del proyecto

```
whatsapp-bot-api/
├── app/
│   ├── main.py                 # FastAPI app principal
│   ├── models/
│   │   ├── database.py         # SQLAlchemy models + conexión BD
│   │   ├── schemas.py          # Re-exports de modelos
│   │   └── pydantic_models.py  # Modelos Pydantic (request/response)
│   ├── routers/
│   │   ├── webhook.py          # Webhook Meta + lógica principal del bot
│   │   ├── clientes.py         # CRUD de clientes
│   │   ├── citas.py            # CRUD de citas + disponibilidad
│   │   ├── inventario.py       # CRUD de inventario
│   │   ├── contabilidad.py     # Pagos + reportes financieros
│   │   └── agenda.py           # Empleados + agenda + marketing
│   ├── services/
│   │   ├── whatsapp.py         # Meta Graph API
│   │   ├── claude_ai.py        # Anthropic Claude API
│   │   ├── elevenlabs.py       # ElevenLabs TTS
│   │   ├── calendar.py         # Google Calendar API
│   │   ├── inventory.py        # Lógica de inventario
│   │   ├── pagos.py            # Stripe API
│   │   └── marketing.py        # Campañas automáticas
│   └── utils/
│       ├── language.py         # Detección de idioma
│       ├── pdf.py              # Generación de PDFs
│       └── reports.py          # Estadísticas y reportes
├── locales/
│   ├── es.json                 # Textos en español
│   ├── en.json                 # Textos en inglés
│   └── pt.json                 # Textos en portugués
├── static/
│   └── facturas/               # PDFs de facturas generadas
├── .env.example                # Variables de entorno de ejemplo
├── requirements.txt            # Dependencias Python
└── README.md                   # Este archivo
```

---

## Flujo del bot (diagrama)

```
Cliente escribe en WhatsApp
         ↓
Meta envía POST /webhook
         ↓
Validar firma HMAC ──✗──→ Rechazar (401)
         ↓ ✓
Extraer número + texto
         ↓
Detectar idioma (es/en/pt)
         ↓
Buscar/crear cliente en BD
         ↓
Cargar historial (últimos 20 msg)
         ↓
Obtener contexto del negocio
         ↓
Claude AI procesa → JSON con intención
         ↓
    ┌────┴────┐
Ejecutar     Responder
acción       al cliente
(cita/pago)  (texto o audio)
         ↓
Guardar en historial
```

---

## Solución de problemas comunes

**El webhook no se verifica con Meta**
- Verifica que `META_VERIFY_TOKEN` sea exactamente igual al configurado en Meta

**Error de firma HMAC**
- Verifica que `META_APP_SECRET` sea el App Secret correcto (no el token de acceso)

**ElevenLabs no genera audio**
- El bot automáticamente hace fallback a texto. Revisa tu API Key y límite de caracteres

**Google Calendar no sincroniza**
- Las citas se guardan igual en la BD. Verifica el refresh token y los permisos OAuth

**Stripe webhook no procesa**
- Usa `stripe listen --forward-to localhost:8000/contabilidad/stripe-webhook` para pruebas locales

**Base de datos no conecta**
- Verifica que `DATABASE_URL` use el formato `postgresql+asyncpg://...` (no `postgresql://`)
