"""
Router de Agenda: vista del día/semana, empleados, asistencia y marketing.
"""
import logging
from typing import List, Optional
from datetime import datetime, timedelta, date
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, func

from app.models.database import (
    get_db, Cita, Cliente, Empleado, Inventario, AsistenciaEmpleado,
    Configuracion, EstadoCita
)
from app.models.pydantic_models import (
    EmpleadoCreate, EmpleadoUpdate, EmpleadoResponse,
    AgendaDiaResponse, AgendaSemanaResponse, CitaResponse,
    AsistenciaCreate, AsistenciaResponse,
    ConfiguracionUpdate, ConfiguracionResponse,
)
from app.services.calendar import obtener_eventos_dia
from app.services.marketing import campana_clientes_inactivos, campana_cumpleanos
from app.utils.reports import obtener_ranking_clientes

logger = logging.getLogger(__name__)
router = APIRouter()


# ==================== EMPLEADOS ====================

@router.post("/empleados", response_model=EmpleadoResponse, status_code=201)
async def crear_empleado(
    datos: EmpleadoCreate,
    db: AsyncSession = Depends(get_db),
):
    """Registra un nuevo empleado"""
    # Verificar teléfono único
    existe = await db.execute(
        select(Empleado).where(Empleado.telefono == datos.telefono)
    )
    if existe.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Ya existe un empleado con ese teléfono")

    nuevo = Empleado(**datos.model_dump())
    db.add(nuevo)
    await db.commit()
    await db.refresh(nuevo)
    return nuevo


@router.get("/empleados", response_model=List[EmpleadoResponse])
async def listar_empleados(
    activo: Optional[bool] = Query(True),
    db: AsyncSession = Depends(get_db),
):
    """Lista todos los empleados"""
    query = select(Empleado)
    if activo is not None:
        query = query.where(Empleado.activo == activo)
    query = query.order_by(Empleado.nombre)
    resultado = await db.execute(query)
    return resultado.scalars().all()


@router.get("/empleados/{empleado_id}", response_model=EmpleadoResponse)
async def obtener_empleado(empleado_id: int, db: AsyncSession = Depends(get_db)):
    """Obtiene los datos de un empleado"""
    resultado = await db.execute(select(Empleado).where(Empleado.id == empleado_id))
    emp = resultado.scalar_one_or_none()
    if not emp:
        raise HTTPException(status_code=404, detail="Empleado no encontrado")
    return emp


@router.patch("/empleados/{empleado_id}", response_model=EmpleadoResponse)
async def actualizar_empleado(
    empleado_id: int,
    datos: EmpleadoUpdate,
    db: AsyncSession = Depends(get_db),
):
    """Actualiza los datos de un empleado"""
    resultado = await db.execute(select(Empleado).where(Empleado.id == empleado_id))
    emp = resultado.scalar_one_or_none()
    if not emp:
        raise HTTPException(status_code=404, detail="Empleado no encontrado")

    for campo, valor in datos.model_dump(exclude_unset=True).items():
        setattr(emp, campo, valor)

    await db.commit()
    await db.refresh(emp)
    return emp


@router.get("/empleados/{empleado_id}/agenda")
async def agenda_empleado(
    empleado_id: int,
    fecha: Optional[datetime] = Query(None, description="Fecha a consultar (default: hoy)"),
    db: AsyncSession = Depends(get_db),
):
    """Obtiene la agenda del día de un empleado específico"""
    dia = (fecha or datetime.utcnow()).date()
    inicio = datetime.combine(dia, datetime.min.time())
    fin = datetime.combine(dia, datetime.max.time())

    resultado = await db.execute(
        select(Cita).where(
            and_(
                Cita.empleado_id == empleado_id,
                Cita.fecha >= inicio,
                Cita.fecha <= fin,
            )
        ).order_by(Cita.hora.asc())
    )
    citas = resultado.scalars().all()

    return {
        "empleado_id": empleado_id,
        "fecha": dia.isoformat(),
        "total_citas": len(citas),
        "citas": [
            {
                "id": c.id,
                "hora": c.hora,
                "estado": c.estado.value,
                "cliente_id": c.cliente_id,
                "servicio_id": c.servicio_id,
            }
            for c in citas
        ],
    }


# ==================== ASISTENCIA ====================

@router.post("/empleados/asistencia/entrada", response_model=AsistenciaResponse, status_code=201)
async def registrar_entrada(
    datos: AsistenciaCreate,
    db: AsyncSession = Depends(get_db),
):
    """Registra la entrada de un empleado (check-in por WhatsApp)"""
    ahora = datetime.utcnow()

    # Verificar si ya registró entrada hoy
    hoy_inicio = ahora.replace(hour=0, minute=0, second=0, microsecond=0)
    ya_entro = await db.execute(
        select(AsistenciaEmpleado).where(
            and_(
                AsistenciaEmpleado.empleado_id == datos.empleado_id,
                AsistenciaEmpleado.fecha >= hoy_inicio,
            )
        )
    )
    registro = ya_entro.scalar_one_or_none()

    if registro:
        raise HTTPException(status_code=409, detail="El empleado ya registró su entrada hoy")

    nueva_asistencia = AsistenciaEmpleado(
        empleado_id=datos.empleado_id,
        fecha=ahora,
        hora_entrada=ahora,
        tipo=datos.tipo,
    )
    db.add(nueva_asistencia)
    await db.commit()
    await db.refresh(nueva_asistencia)
    return nueva_asistencia


@router.post("/empleados/asistencia/salida")
async def registrar_salida(
    empleado_id: int,
    db: AsyncSession = Depends(get_db),
):
    """Registra la salida de un empleado"""
    ahora = datetime.utcnow()
    hoy_inicio = ahora.replace(hour=0, minute=0, second=0, microsecond=0)

    resultado = await db.execute(
        select(AsistenciaEmpleado).where(
            and_(
                AsistenciaEmpleado.empleado_id == empleado_id,
                AsistenciaEmpleado.fecha >= hoy_inicio,
                AsistenciaEmpleado.hora_salida.is_(None),
            )
        )
    )
    registro = resultado.scalar_one_or_none()
    if not registro:
        raise HTTPException(status_code=404, detail="No se encontró registro de entrada para hoy")

    registro.hora_salida = ahora
    horas_trabajadas = (ahora - registro.hora_entrada).total_seconds() / 3600 if registro.hora_entrada else 0
    await db.commit()

    return {
        "mensaje": "Salida registrada",
        "hora_entrada": registro.hora_entrada.isoformat() if registro.hora_entrada else None,
        "hora_salida": ahora.isoformat(),
        "horas_trabajadas": round(horas_trabajadas, 2),
    }


# ==================== AGENDA DÍA/SEMANA ====================

@router.get("/dia")
async def agenda_dia(
    fecha: Optional[str] = Query(None, description="Fecha en formato YYYY-MM-DD (default: hoy)"),
    db: AsyncSession = Depends(get_db),
):
    """Vista completa de la agenda del día, incluyendo eventos de Google Calendar"""
    if fecha:
        dia = datetime.strptime(fecha, "%Y-%m-%d")
    else:
        dia = datetime.utcnow()

    inicio = dia.replace(hour=0, minute=0, second=0, microsecond=0)
    fin = dia.replace(hour=23, minute=59, second=59, microsecond=999999)

    # Citas de la BD
    citas_res = await db.execute(
        select(Cita).where(
            and_(Cita.fecha >= inicio, Cita.fecha <= fin)
        ).order_by(Cita.hora.asc())
    )
    citas = citas_res.scalars().all()

    # Eventos de Google Calendar (puede incluir bloqueos externos)
    eventos_google = []
    try:
        eventos_google = await obtener_eventos_dia(dia)
    except Exception as e:
        logger.warning(f"No se pudieron obtener eventos de Google Calendar: {e}")

    # Calcular ingresos esperados
    ingresos_esperados = 0.0
    for cita in citas:
        if cita.servicio_id:
            serv_res = await db.execute(select(Inventario).where(Inventario.id == cita.servicio_id))
            servicio = serv_res.scalar_one_or_none()
            if servicio:
                ingresos_esperados += servicio.precio

    return {
        "fecha": dia.strftime("%d/%m/%Y"),
        "dia_semana": dia.strftime("%A"),
        "total_citas": len(citas),
        "ingresos_esperados": round(ingresos_esperados, 2),
        "citas": [
            {
                "id": c.id,
                "hora": c.hora,
                "estado": c.estado.value,
                "cliente_id": c.cliente_id,
                "servicio_id": c.servicio_id,
                "empleado_id": c.empleado_id,
            }
            for c in citas
        ],
        "eventos_calendario": eventos_google,
    }


@router.get("/semana")
async def agenda_semana(
    fecha_inicio: Optional[str] = Query(None, description="Inicio de semana YYYY-MM-DD (default: lunes de esta semana)"),
    db: AsyncSession = Depends(get_db),
):
    """Vista completa de la agenda semanal"""
    if fecha_inicio:
        inicio_semana = datetime.strptime(fecha_inicio, "%Y-%m-%d")
    else:
        hoy = datetime.utcnow()
        inicio_semana = hoy - timedelta(days=hoy.weekday())
    inicio_semana = inicio_semana.replace(hour=0, minute=0, second=0, microsecond=0)

    dias = []
    for i in range(7):
        dia_actual = inicio_semana + timedelta(days=i)
        fin_dia = dia_actual.replace(hour=23, minute=59, second=59)

        citas_res = await db.execute(
            select(Cita).where(
                and_(Cita.fecha >= dia_actual, Cita.fecha <= fin_dia)
            ).order_by(Cita.hora.asc())
        )
        citas = citas_res.scalars().all()

        ingresos = 0.0
        for cita in citas:
            if cita.servicio_id:
                serv_res = await db.execute(select(Inventario).where(Inventario.id == cita.servicio_id))
                srv = serv_res.scalar_one_or_none()
                if srv:
                    ingresos += srv.precio

        dias.append({
            "fecha": dia_actual.strftime("%d/%m/%Y"),
            "dia_semana": dia_actual.strftime("%A"),
            "total_citas": len(citas),
            "ingresos_esperados": round(ingresos, 2),
        })

    return {
        "semana_inicio": inicio_semana.strftime("%d/%m/%Y"),
        "semana_fin": (inicio_semana + timedelta(days=6)).strftime("%d/%m/%Y"),
        "dias": dias,
    }


# ==================== MARKETING ====================

@router.post("/marketing/ejecutar-inactivos")
async def ejecutar_campana_inactivos(db: AsyncSession = Depends(get_db)):
    """Ejecuta manualmente la campaña de clientes inactivos"""
    enviados = await campana_clientes_inactivos(db)
    return {"mensaje": f"Campaña ejecutada: {enviados} mensajes enviados"}


@router.post("/marketing/ejecutar-cumpleanos")
async def ejecutar_campana_cumpleanos(db: AsyncSession = Depends(get_db)):
    """Ejecuta manualmente la campaña de cumpleaños"""
    enviados = await campana_cumpleanos(db)
    return {"mensaje": f"Campaña de cumpleaños ejecutada: {enviados} mensajes enviados"}


@router.get("/ranking-clientes")
async def ranking_mejores_clientes(
    limite: int = Query(10, ge=1, le=50),
    mes: Optional[int] = Query(None, ge=1, le=12),
    anio: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Ranking de los mejores clientes por gasto"""
    return await obtener_ranking_clientes(db, limite, mes, anio)


# ==================== CONFIGURACIÓN ====================

@router.get("/configuracion", response_model=ConfiguracionResponse)
async def obtener_configuracion(db: AsyncSession = Depends(get_db)):
    """Obtiene la configuración general del negocio"""
    resultado = await db.execute(select(Configuracion).limit(1))
    config = resultado.scalar_one_or_none()
    if not config:
        raise HTTPException(status_code=404, detail="Configuración no encontrada")
    return config


@router.patch("/configuracion", response_model=ConfiguracionResponse)
async def actualizar_configuracion(
    datos: ConfiguracionUpdate,
    db: AsyncSession = Depends(get_db),
):
    """Actualiza la configuración general del negocio"""
    resultado = await db.execute(select(Configuracion).limit(1))
    config = resultado.scalar_one_or_none()
    if not config:
        raise HTTPException(status_code=404, detail="Configuración no encontrada")

    for campo, valor in datos.model_dump(exclude_unset=True).items():
        setattr(config, campo, valor)

    await db.commit()
    await db.refresh(config)
    return config
