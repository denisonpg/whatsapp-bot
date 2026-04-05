"""
Modelos Pydantic para validación de requests y responses de la API
"""
from pydantic import BaseModel, EmailStr, Field, validator
from typing import Optional, List, Dict, Any
from datetime import datetime
from enum import Enum


# ==================== ENUMS ====================

class EstadoCitaEnum(str, Enum):
    PENDIENTE = "pendiente"
    CONFIRMADA = "confirmada"
    CANCELADA = "cancelada"
    COMPLETADA = "completada"
    EN_ESPERA = "en_espera"


class EstadoPagoEnum(str, Enum):
    PENDIENTE = "pendiente"
    PAGADO = "pagado"
    FALLIDO = "fallido"
    REEMBOLSADO = "reembolsado"


class MetodoPagoEnum(str, Enum):
    EFECTIVO = "efectivo"
    TARJETA = "tarjeta"
    TRANSFERENCIA = "transferencia"
    STRIPE = "stripe"


# ==================== CLIENTES ====================

class ClienteBase(BaseModel):
    nombre: str = Field(..., min_length=2, max_length=200)
    telefono: str = Field(..., min_length=7, max_length=20)
    email: Optional[str] = None
    idioma: Optional[str] = "es"
    cumpleanos: Optional[datetime] = None
    notas: Optional[str] = None


class ClienteCreate(ClienteBase):
    referido_por: Optional[int] = None


class ClienteUpdate(BaseModel):
    nombre: Optional[str] = None
    email: Optional[str] = None
    idioma: Optional[str] = None
    cumpleanos: Optional[datetime] = None
    notas: Optional[str] = None
    activo: Optional[bool] = None


class ClienteResponse(ClienteBase):
    id: int
    fecha_registro: datetime
    ultima_visita: Optional[datetime] = None
    codigo_referido: Optional[str] = None
    descuentos_acumulados: float = 0.0
    activo: bool

    class Config:
        from_attributes = True


# ==================== EMPLEADOS ====================

class EmpleadoBase(BaseModel):
    nombre: str = Field(..., min_length=2, max_length=200)
    telefono: str = Field(..., min_length=7, max_length=20)
    especialidad: Optional[str] = None
    porcentaje_comision: Optional[float] = Field(default=0.0, ge=0, le=100)
    horario_json: Optional[Dict[str, Any]] = None


class EmpleadoCreate(EmpleadoBase):
    pass


class EmpleadoUpdate(BaseModel):
    nombre: Optional[str] = None
    especialidad: Optional[str] = None
    activo: Optional[bool] = None
    porcentaje_comision: Optional[float] = None
    horario_json: Optional[Dict[str, Any]] = None


class EmpleadoResponse(EmpleadoBase):
    id: int
    activo: bool
    fecha_ingreso: datetime

    class Config:
        from_attributes = True


# ==================== INVENTARIO ====================

class InventarioBase(BaseModel):
    nombre: str = Field(..., min_length=2, max_length=300)
    descripcion: Optional[str] = None
    precio: float = Field(..., gt=0)
    stock: int = Field(default=0, ge=-1)
    stock_minimo: int = Field(default=5, ge=0)
    categoria: Optional[str] = None
    duracion_minutos: Optional[int] = Field(default=60, gt=0)
    imagen_url: Optional[str] = None


class InventarioCreate(InventarioBase):
    pass


class InventarioUpdate(BaseModel):
    nombre: Optional[str] = None
    descripcion: Optional[str] = None
    precio: Optional[float] = None
    stock: Optional[int] = None
    stock_minimo: Optional[int] = None
    categoria: Optional[str] = None
    activo: Optional[bool] = None
    duracion_minutos: Optional[int] = None


class InventarioResponse(InventarioBase):
    id: int
    activo: bool
    fecha_creacion: datetime
    alerta_stock: bool = False  # True si stock <= stock_minimo

    class Config:
        from_attributes = True


# ==================== CITAS ====================

class CitaBase(BaseModel):
    cliente_id: int
    empleado_id: Optional[int] = None
    servicio_id: Optional[int] = None
    fecha: datetime
    hora: str = Field(..., pattern=r"^\d{2}:\d{2}$")
    notas: Optional[str] = None


class CitaCreate(CitaBase):
    pass


class CitaUpdate(BaseModel):
    empleado_id: Optional[int] = None
    servicio_id: Optional[int] = None
    fecha: Optional[datetime] = None
    hora: Optional[str] = None
    estado: Optional[EstadoCitaEnum] = None
    notas: Optional[str] = None
    calificacion: Optional[int] = Field(None, ge=1, le=5)


class CitaResponse(CitaBase):
    id: int
    estado: EstadoCitaEnum
    google_event_id: Optional[str] = None
    calificacion: Optional[int] = None
    recordatorio_enviado: bool
    fecha_creacion: datetime

    class Config:
        from_attributes = True


class VerificarDisponibilidadRequest(BaseModel):
    fecha: datetime
    hora: str
    empleado_id: Optional[int] = None
    duracion_minutos: Optional[int] = 60


class DisponibilidadResponse(BaseModel):
    disponible: bool
    mensaje: str
    horarios_alternativos: Optional[List[str]] = None


# ==================== PAGOS ====================

class PagoBase(BaseModel):
    cliente_id: int
    cita_id: Optional[int] = None
    monto: float = Field(..., gt=0)
    concepto: Optional[str] = None


class PagoCreate(PagoBase):
    metodo: Optional[MetodoPagoEnum] = MetodoPagoEnum.STRIPE


class PagoUpdate(BaseModel):
    estado: Optional[EstadoPagoEnum] = None
    metodo: Optional[MetodoPagoEnum] = None


class PagoResponse(PagoBase):
    id: int
    metodo: Optional[MetodoPagoEnum] = None
    stripe_link: Optional[str] = None
    factura_pdf: Optional[str] = None
    fecha: datetime
    estado: EstadoPagoEnum
    factura_enviada: bool

    class Config:
        from_attributes = True


# ==================== COMISIONES ====================

class ComisionResponse(BaseModel):
    id: int
    empleado_id: int
    pago_id: int
    porcentaje: float
    monto: float
    fecha: datetime
    pagada: bool

    class Config:
        from_attributes = True


# ==================== AGENDA ====================

class AgendaDiaResponse(BaseModel):
    fecha: str
    citas: List[CitaResponse]
    total_citas: int
    ingresos_esperados: float


class AgendaSemanaResponse(BaseModel):
    semana_inicio: str
    semana_fin: str
    dias: List[AgendaDiaResponse]


# ==================== CONFIGURACION ====================

class ConfiguracionUpdate(BaseModel):
    nombre_negocio: Optional[str] = None
    telefono_dueno: Optional[str] = None
    horarios_json: Optional[Dict[str, Any]] = None
    servicios_descripcion: Optional[str] = None
    descuentos_json: Optional[Dict[str, Any]] = None
    mensaje_bienvenida: Optional[str] = None


class ConfiguracionResponse(BaseModel):
    id: int
    nombre_negocio: str
    telefono_dueno: Optional[str] = None
    horarios_json: Optional[Dict[str, Any]] = None
    servicios_descripcion: Optional[str] = None
    descuentos_json: Optional[Dict[str, Any]] = None
    mensaje_bienvenida: Optional[str] = None

    class Config:
        from_attributes = True


# ==================== WEBHOOK ====================

class WebhookVerification(BaseModel):
    hub_mode: str
    hub_challenge: str
    hub_verify_token: str


class WhatsAppMessage(BaseModel):
    from_number: str
    message_id: str
    timestamp: str
    type: str  # text, audio, image, etc.
    text: Optional[str] = None
    audio_url: Optional[str] = None
    image_url: Optional[str] = None


# ==================== REPORTES ====================

class ReporteRequest(BaseModel):
    fecha_inicio: datetime
    fecha_fin: datetime
    tipo: str = Field(..., description="diario|semanal|mensual")


class ReporteResponse(BaseModel):
    periodo: str
    total_ingresos: float
    total_citas: int
    citas_completadas: int
    citas_canceladas: int
    mejor_servicio: Optional[str] = None
    mejor_cliente: Optional[str] = None
    dias_mas_ocupados: List[str]
    comisiones_totales: float
    generado_en: datetime


# ==================== MARKETING ====================

class PromocionCreate(BaseModel):
    tipo: str
    mensaje: str
    fecha_envio: Optional[datetime] = None
    clientes_ids: Optional[List[int]] = None  # None = todos
    datos_extra: Optional[Dict[str, Any]] = None


class EncuestaRespuesta(BaseModel):
    cita_id: int
    calificacion: int = Field(..., ge=1, le=5)
    comentario: Optional[str] = None


# ==================== LISTA DE ESPERA ====================

class ListaEsperaCreate(BaseModel):
    cliente_id: int
    servicio_id: Optional[int] = None
    empleado_id: Optional[int] = None
    fecha_preferida: Optional[datetime] = None


class ListaEsperaResponse(BaseModel):
    id: int
    cliente_id: int
    servicio_id: Optional[int] = None
    empleado_id: Optional[int] = None
    fecha_preferida: Optional[datetime] = None
    fecha_solicitud: datetime
    notificado: bool

    class Config:
        from_attributes = True


# ==================== ASISTENCIA ====================

class AsistenciaCreate(BaseModel):
    empleado_id: int
    tipo: str = "presente"


class AsistenciaResponse(BaseModel):
    id: int
    empleado_id: int
    fecha: datetime
    hora_entrada: Optional[datetime] = None
    hora_salida: Optional[datetime] = None
    tipo: str

    class Config:
        from_attributes = True


# ==================== RESPUESTA IA ====================

class RespuestaIA(BaseModel):
    """Estructura de respuesta que devuelve Claude"""
    respuesta: str
    intencion: str
    accion: Optional[str] = None
    datos: Optional[Dict[str, Any]] = {}
    voz: Optional[bool] = False
    idioma: Optional[str] = "es"
