"""
Router de Citas: CRUD, disponibilidad, lista de espera y sincronización con Google Calendar.
"""
import logging
from typing import List, Optional
from datetime import datetime, timedelta
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, func

from app.models.database import (
    get_db, Cita, Cliente, Empleado, Inventario, ListaEspera,
    EstadoCita, Configuracion
)
from app.models.pydantic_models import (
    CitaCreate, CitaUpdate, CitaResponse,
    VerificarDisponibilidadRequest, DisponibilidadResponse,
    ListaEsperaCreate, ListaEsperaResponse,
)
from app.services import whatsapp
from app.services.calendar import (
    crear_evento, actualizar_evento, cancelar_evento,
    verificar_disponibilidad, obtener_horarios_disponibles
)
from app.services.marketing import (
    notificar_dueno_nueva_cita, notificar_empleado_nueva_cita
)

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("", response_model=CitaResponse, status_code=201)
async def crear_cita(
    cita_data: CitaCreate,
    db: AsyncSession = Depends(get_db),
):
    """
    Crea una nueva cita verificando disponibilidad.
    Sincroniza con Google Calendar y notifica al empleado y dueño.
    """
    # Verificar que el cliente existe
    cliente_res = await db.execute(select(Cliente).where(Cliente.id == cita_data.cliente_id))
    cliente = cliente_res.scalar_one_or_none()
    if not cliente:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")

    # Obtener datos del servicio si se especificó
    servicio = None
    duracion = 60
    if cita_data.servicio_id:
        serv_res = await db.execute(select(Inventario).where(Inventario.id == cita_data.servicio_id))
        servicio = serv_res.scalar_one_or_none()
        if not servicio:
            raise HTTPException(status_code=404, detail="Servicio no encontrado")
        duracion = servicio.duracion_minutos or 60

    # Verificar disponibilidad en Google Calendar
    disponible = True
    try:
        disponible = await verificar_disponibilidad(cita_data.fecha, duracion)
    except Exception as e:
        logger.warning(f"No se pudo verificar disponibilidad en Google Calendar: {e}")

    if not disponible:
        raise HTTPException(
            status_code=409,
            detail="El horario solicitado no está disponible. Usa POST /citas/lista-espera para unirte a la lista de espera."
        )

    # Crear la cita
    nueva_cita = Cita(**cita_data.model_dump())
    db.add(nueva_cita)
    await db.flush()

    # Crear evento en Google Calendar (con fallback)
    titulo_evento = f"Cita - {cliente.nombre}"
    if servicio:
        titulo_evento += f" | {servicio.nombre}"

    try:
        event_id = await crear_evento(
            titulo=titulo_evento,
            fecha_inicio=cita_data.fecha,
            duracion_minutos=duracion,
            descripcion=f"Cliente: {cliente.nombre}\nTeléfono: {cliente.telefono}\n{cita_data.notas or ''}",
        )
        if event_id:
            nueva_cita.google_event_id = event_id
    except Exception as e:
        logger.warning(f"No se pudo crear evento en Google Calendar (cita guardada igual): {e}")

    await db.commit()
    await db.refresh(nueva_cita)

    # Notificaciones asíncronas
    try:
        await notificar_dueno_nueva_cita(
            cliente_nombre=cliente.nombre,
            fecha=cita_data.fecha,
            hora=cita_data.hora,
            servicio_nombre=servicio.nombre if servicio else None,
        )
    except Exception:
        pass

    if cita_data.empleado_id:
        try:
            emp_res = await db.execute(select(Empleado).where(Empleado.id == cita_data.empleado_id))
            empleado = emp_res.scalar_one_or_none()
            if empleado and empleado.telefono:
                await notificar_empleado_nueva_cita(
                    empleado_telefono=empleado.telefono,
                    cliente_nombre=cliente.nombre,
                    fecha=cita_data.fecha,
                    hora=cita_data.hora,
                    servicio_nombre=servicio.nombre if servicio else None,
                )
        except Exception:
            pass

    return nueva_cita


@router.get("", response_model=List[CitaResponse])
async def listar_citas(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    fecha_desde: Optional[datetime] = Query(None),
    fecha_hasta: Optional[datetime] = Query(None),
    estado: Optional[str] = Query(None),
    empleado_id: Optional[int] = Query(None),
    cliente_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Lista citas con filtros opcionales"""
    query = select(Cita)

    if fecha_desde:
        query = query.where(Cita.fecha >= fecha_desde)
    if fecha_hasta:
        query = query.where(Cita.fecha <= fecha_hasta)
    if estado:
        query = query.where(Cita.estado == estado)
    if empleado_id:
        query = query.where(Cita.empleado_id == empleado_id)
    if cliente_id:
        query = query.where(Cita.cliente_id == cliente_id)

    query = query.order_by(Cita.fecha.asc()).offset(skip).limit(limit)
    resultado = await db.execute(query)
    return resultado.scalars().all()


@router.get("/hoy")
async def citas_de_hoy(db: AsyncSession = Depends(get_db)):
    """Obtiene todas las citas del día de hoy"""
    hoy = datetime.utcnow().date()
    inicio = datetime.combine(hoy, datetime.min.time())
    fin = datetime.combine(hoy, datetime.max.time())

    resultado = await db.execute(
        select(Cita)
        .where(and_(Cita.fecha >= inicio, Cita.fecha <= fin))
        .order_by(Cita.hora.asc())
    )
    citas = resultado.scalars().all()
    return {
        "fecha": hoy.isoformat(),
        "total": len(citas),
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
    }


@router.post("/verificar-disponibilidad", response_model=DisponibilidadResponse)
async def verificar_disponibilidad_endpoint(
    datos: VerificarDisponibilidadRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Verifica si un horario está disponible y retorna horarios alternativos si no lo está.
    """
    duracion = datos.duracion_minutos or 60

    disponible = await verificar_disponibilidad(datos.fecha, duracion)

    if disponible:
        return DisponibilidadResponse(disponible=True, mensaje="Horario disponible")

    # Calcular horarios alternativos para el mismo día
    config_res = await db.execute(select(Configuracion).limit(1))
    config = config_res.scalar_one_or_none()
    horarios_json = config.horarios_json if config else {}

    dia_semana = datos.fecha.strftime("%A").lower()
    traduccion_dias = {
        "monday": "lunes", "tuesday": "martes", "wednesday": "miercoles",
        "thursday": "jueves", "friday": "viernes", "saturday": "sabado", "sunday": "domingo"
    }
    dia_key = traduccion_dias.get(dia_semana, dia_semana)
    info_dia = horarios_json.get(dia_key, {})
    apertura = info_dia.get("apertura", "09:00")
    cierre = info_dia.get("cierre", "18:00")

    alternativos = await obtener_horarios_disponibles(datos.fecha, duracion, apertura, cierre)

    return DisponibilidadResponse(
        disponible=False,
        mensaje="Horario no disponible. Aquí tienes opciones alternativas:",
        horarios_alternativos=alternativos[:5],
    )


@router.get("/{cita_id}", response_model=CitaResponse)
async def obtener_cita(cita_id: int, db: AsyncSession = Depends(get_db)):
    """Obtiene una cita por su ID"""
    resultado = await db.execute(select(Cita).where(Cita.id == cita_id))
    cita = resultado.scalar_one_or_none()
    if not cita:
        raise HTTPException(status_code=404, detail="Cita no encontrada")
    return cita


@router.patch("/{cita_id}", response_model=CitaResponse)
async def actualizar_cita(
    cita_id: int,
    datos: CitaUpdate,
    db: AsyncSession = Depends(get_db),
):
    """Actualiza una cita. Si cambia la fecha, sincroniza con Google Calendar."""
    resultado = await db.execute(select(Cita).where(Cita.id == cita_id))
    cita = resultado.scalar_one_or_none()
    if not cita:
        raise HTTPException(status_code=404, detail="Cita no encontrada")

    fecha_anterior = cita.fecha
    for campo, valor in datos.model_dump(exclude_unset=True).items():
        setattr(cita, campo, valor)

    # Sincronizar con Google Calendar si cambió la fecha
    if datos.fecha and datos.fecha != fecha_anterior and cita.google_event_id:
        try:
            await actualizar_evento(cita.google_event_id, fecha_inicio=datos.fecha)
        except Exception as e:
            logger.warning(f"No se pudo actualizar evento en Google Calendar: {e}")

    await db.commit()
    await db.refresh(cita)
    return cita


@router.delete("/{cita_id}", status_code=204)
async def cancelar_cita_endpoint(
    cita_id: int,
    notificar_cliente: bool = Query(True),
    db: AsyncSession = Depends(get_db),
):
    """Cancela una cita y elimina el evento de Google Calendar"""
    resultado = await db.execute(select(Cita).where(Cita.id == cita_id))
    cita = resultado.scalar_one_or_none()
    if not cita:
        raise HTTPException(status_code=404, detail="Cita no encontrada")

    cita.estado = EstadoCita.CANCELADA

    # Cancelar en Google Calendar
    if cita.google_event_id:
        try:
            await cancelar_evento(cita.google_event_id)
        except Exception as e:
            logger.warning(f"No se pudo cancelar evento en Google Calendar: {e}")

    await db.commit()

    # Notificar al cliente si se solicitó
    if notificar_cliente:
        try:
            cliente_res = await db.execute(select(Cliente).where(Cliente.id == cita.cliente_id))
            cliente = cliente_res.scalar_one_or_none()
            if cliente:
                msg_map = {
                    "es": f"Tu cita del {cita.fecha.strftime('%d/%m/%Y')} a las {cita.hora} ha sido cancelada. Escríbenos si deseas reagendar.",
                    "en": f"Your appointment on {cita.fecha.strftime('%m/%d/%Y')} at {cita.hora} has been cancelled. Write us if you'd like to reschedule.",
                    "pt": f"Sua consulta de {cita.fecha.strftime('%d/%m/%Y')} às {cita.hora} foi cancelada. Escreva-nos se quiser remarcar.",
                }
                await whatsapp.enviar_mensaje_texto(
                    cliente.telefono,
                    msg_map.get(cliente.idioma, msg_map["es"])
                )
        except Exception:
            pass


@router.post("/lista-espera", response_model=ListaEsperaResponse, status_code=201)
async def agregar_lista_espera(
    datos: ListaEsperaCreate,
    db: AsyncSession = Depends(get_db),
):
    """Agrega un cliente a la lista de espera cuando no hay disponibilidad"""
    # Verificar que el cliente existe
    cliente_res = await db.execute(select(Cliente).where(Cliente.id == datos.cliente_id))
    if not cliente_res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Cliente no encontrado")

    from app.models.database import ListaEspera
    nueva_espera = ListaEspera(**datos.model_dump())
    db.add(nueva_espera)
    await db.commit()
    await db.refresh(nueva_espera)
    return nueva_espera


@router.get("/lista-espera/pendientes", response_model=List[ListaEsperaResponse])
async def listar_espera_pendientes(db: AsyncSession = Depends(get_db)):
    """Lista todos los clientes en espera activa"""
    from app.models.database import ListaEspera
    resultado = await db.execute(
        select(ListaEspera).where(ListaEspera.activo == True).order_by(ListaEspera.fecha_solicitud.asc())
    )
    return resultado.scalars().all()


@router.post("/{cita_id}/completar", response_model=CitaResponse)
async def completar_cita(
    cita_id: int,
    db: AsyncSession = Depends(get_db),
):
    """Marca una cita como completada y envía encuesta de satisfacción"""
    from app.services.marketing import enviar_encuesta_satisfaccion

    resultado = await db.execute(select(Cita).where(Cita.id == cita_id))
    cita = resultado.scalar_one_or_none()
    if not cita:
        raise HTTPException(status_code=404, detail="Cita no encontrada")

    cita.estado = EstadoCita.COMPLETADA
    await db.commit()
    await db.refresh(cita)

    # Enviar encuesta de satisfacción
    try:
        cliente_res = await db.execute(select(Cliente).where(Cliente.id == cita.cliente_id))
        cliente = cliente_res.scalar_one_or_none()
        if cliente:
            await enviar_encuesta_satisfaccion(db, cita, cliente)
    except Exception as e:
        logger.warning(f"No se pudo enviar encuesta para cita {cita_id}: {e}")

    return cita
