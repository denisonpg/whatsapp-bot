"""
Router CRUD de Clientes con historial y seguimiento.
"""
import logging
import random
import string
from typing import List, Optional
from datetime import datetime, timedelta
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, func

from app.models.database import get_db, Cliente, Conversacion, Cita
from app.models.pydantic_models import (
    ClienteCreate, ClienteUpdate, ClienteResponse
)

logger = logging.getLogger(__name__)
router = APIRouter()


def _generar_codigo_referido() -> str:
    """Genera un código único de referido"""
    return "REF-" + "".join(random.choices(string.ascii_uppercase + string.digits, k=6))


@router.post("", response_model=ClienteResponse, status_code=201)
async def crear_cliente(
    cliente_data: ClienteCreate,
    db: AsyncSession = Depends(get_db),
):
    """Crea un nuevo cliente en la base de datos"""
    # Verificar si ya existe el teléfono
    existe = await db.execute(
        select(Cliente).where(Cliente.telefono == cliente_data.telefono)
    )
    if existe.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Ya existe un cliente con ese número de teléfono")

    nuevo_cliente = Cliente(
        **cliente_data.model_dump(),
        codigo_referido=_generar_codigo_referido(),
    )
    db.add(nuevo_cliente)
    await db.commit()
    await db.refresh(nuevo_cliente)
    return nuevo_cliente


@router.get("", response_model=List[ClienteResponse])
async def listar_clientes(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    buscar: Optional[str] = Query(None, description="Buscar por nombre o teléfono"),
    activo: Optional[bool] = Query(None),
    idioma: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Lista todos los clientes con filtros opcionales"""
    query = select(Cliente)

    if buscar:
        query = query.where(
            Cliente.nombre.ilike(f"%{buscar}%") | Cliente.telefono.ilike(f"%{buscar}%")
        )
    if activo is not None:
        query = query.where(Cliente.activo == activo)
    if idioma:
        query = query.where(Cliente.idioma == idioma)

    query = query.order_by(Cliente.fecha_registro.desc()).offset(skip).limit(limit)
    resultado = await db.execute(query)
    return resultado.scalars().all()


@router.get("/inactivos", response_model=List[ClienteResponse])
async def clientes_inactivos(
    dias: int = Query(30, ge=1, description="Días sin visita"),
    db: AsyncSession = Depends(get_db),
):
    """Lista clientes que no han visitado en X días"""
    fecha_limite = datetime.utcnow() - timedelta(days=dias)
    resultado = await db.execute(
        select(Cliente).where(
            and_(
                Cliente.activo == True,
                Cliente.ultima_visita <= fecha_limite,
            )
        ).order_by(Cliente.ultima_visita.asc())
    )
    return resultado.scalars().all()


@router.get("/cumpleanos-hoy", response_model=List[ClienteResponse])
async def clientes_cumpleanos_hoy(db: AsyncSession = Depends(get_db)):
    """Lista clientes con cumpleaños hoy"""
    hoy = datetime.utcnow()
    resultado = await db.execute(
        select(Cliente).where(
            and_(
                Cliente.activo == True,
                func.extract("month", Cliente.cumpleanos) == hoy.month,
                func.extract("day", Cliente.cumpleanos) == hoy.day,
            )
        )
    )
    return resultado.scalars().all()


@router.get("/{cliente_id}", response_model=ClienteResponse)
async def obtener_cliente(
    cliente_id: int,
    db: AsyncSession = Depends(get_db),
):
    """Obtiene un cliente por su ID"""
    resultado = await db.execute(select(Cliente).where(Cliente.id == cliente_id))
    cliente = resultado.scalar_one_or_none()
    if not cliente:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")
    return cliente


@router.patch("/{cliente_id}", response_model=ClienteResponse)
async def actualizar_cliente(
    cliente_id: int,
    datos: ClienteUpdate,
    db: AsyncSession = Depends(get_db),
):
    """Actualiza los datos de un cliente"""
    resultado = await db.execute(select(Cliente).where(Cliente.id == cliente_id))
    cliente = resultado.scalar_one_or_none()
    if not cliente:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")

    for campo, valor in datos.model_dump(exclude_unset=True).items():
        setattr(cliente, campo, valor)

    await db.commit()
    await db.refresh(cliente)
    return cliente


@router.delete("/{cliente_id}", status_code=204)
async def eliminar_cliente(
    cliente_id: int,
    db: AsyncSession = Depends(get_db),
):
    """Desactiva un cliente (soft delete)"""
    resultado = await db.execute(select(Cliente).where(Cliente.id == cliente_id))
    cliente = resultado.scalar_one_or_none()
    if not cliente:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")

    cliente.activo = False
    await db.commit()


@router.get("/{cliente_id}/historial")
async def historial_conversacion(
    cliente_id: int,
    limite: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
):
    """Obtiene el historial completo de conversaciones de un cliente"""
    resultado = await db.execute(select(Cliente).where(Cliente.id == cliente_id))
    if not resultado.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Cliente no encontrado")

    hist_res = await db.execute(
        select(Conversacion)
        .where(Conversacion.cliente_id == cliente_id)
        .order_by(Conversacion.timestamp.desc())
        .limit(limite)
    )
    historial = hist_res.scalars().all()

    return {
        "cliente_id": cliente_id,
        "total_mensajes": len(historial),
        "mensajes": [
            {
                "id": h.id,
                "rol": h.rol.value,
                "mensaje": h.mensaje,
                "timestamp": h.timestamp.isoformat(),
            }
            for h in reversed(historial)
        ],
    }


@router.get("/{cliente_id}/citas")
async def citas_cliente(
    cliente_id: int,
    estado: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Obtiene todas las citas de un cliente"""
    resultado = await db.execute(select(Cliente).where(Cliente.id == cliente_id))
    if not resultado.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Cliente no encontrado")

    query = select(Cita).where(Cita.cliente_id == cliente_id)
    if estado:
        query = query.where(Cita.estado == estado)
    query = query.order_by(Cita.fecha.desc())

    citas_res = await db.execute(query)
    citas = citas_res.scalars().all()

    return {
        "cliente_id": cliente_id,
        "total_citas": len(citas),
        "citas": [
            {
                "id": c.id,
                "fecha": c.fecha.isoformat(),
                "hora": c.hora,
                "estado": c.estado.value,
                "calificacion": c.calificacion,
            }
            for c in citas
        ],
    }
