"""
Router de Quejas y feedback negativo.
Registra, gestiona y resuelve quejas de clientes.
"""
import logging
from typing import List, Optional
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from pydantic import BaseModel, Field

from app.models.database import get_db, Queja, Cliente
from app.services.whatsapp import enviar_mensaje_texto

logger = logging.getLogger(__name__)
router = APIRouter()


class QuejaCreate(BaseModel):
    cliente_id: int
    descripcion: str = Field(..., min_length=5)
    notas_internas: Optional[str] = None


class QuejaUpdate(BaseModel):
    estado: Optional[str] = None  # abierta, en_proceso, resuelta
    notas_internas: Optional[str] = None


class QuejaResponse(BaseModel):
    id: int
    cliente_id: int
    descripcion: str
    estado: str
    fecha: datetime
    resuelta_en: Optional[datetime] = None
    notas_internas: Optional[str] = None

    class Config:
        from_attributes = True


@router.post("", response_model=QuejaResponse, status_code=201)
async def registrar_queja(datos: QuejaCreate, db: AsyncSession = Depends(get_db)):
    """Registra una nueva queja de un cliente"""
    cliente_res = await db.execute(select(Cliente).where(Cliente.id == datos.cliente_id))
    if not cliente_res.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Cliente no encontrado")

    nueva = Queja(**datos.model_dump())
    db.add(nueva)
    await db.commit()
    await db.refresh(nueva)
    return nueva


@router.get("", response_model=List[QuejaResponse])
async def listar_quejas(
    estado: Optional[str] = Query(None),
    cliente_id: Optional[int] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Lista quejas con filtros"""
    query = select(Queja)
    if estado:
        query = query.where(Queja.estado == estado)
    if cliente_id:
        query = query.where(Queja.cliente_id == cliente_id)
    query = query.order_by(Queja.fecha.desc())
    resultado = await db.execute(query)
    return resultado.scalars().all()


@router.patch("/{queja_id}", response_model=QuejaResponse)
async def actualizar_queja(
    queja_id: int,
    datos: QuejaUpdate,
    db: AsyncSession = Depends(get_db),
):
    """Actualiza el estado de una queja"""
    resultado = await db.execute(select(Queja).where(Queja.id == queja_id))
    queja = resultado.scalar_one_or_none()
    if not queja:
        raise HTTPException(status_code=404, detail="Queja no encontrada")

    if datos.estado:
        queja.estado = datos.estado
        if datos.estado == "resuelta":
            queja.resuelta_en = datetime.utcnow()
    if datos.notas_internas is not None:
        queja.notas_internas = datos.notas_internas

    await db.commit()
    await db.refresh(queja)
    return queja


@router.post("/{queja_id}/responder")
async def responder_queja(
    queja_id: int,
    mensaje: str,
    db: AsyncSession = Depends(get_db),
):
    """Envía una respuesta al cliente por WhatsApp y marca la queja como en proceso"""
    resultado = await db.execute(select(Queja).where(Queja.id == queja_id))
    queja = resultado.scalar_one_or_none()
    if not queja:
        raise HTTPException(status_code=404, detail="Queja no encontrada")

    cliente_res = await db.execute(select(Cliente).where(Cliente.id == queja.cliente_id))
    cliente = cliente_res.scalar_one_or_none()
    if not cliente:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")

    enviado = await enviar_mensaje_texto(cliente.telefono, mensaje)
    if enviado:
        queja.estado = "en_proceso"
        await db.commit()

    return {"enviado": enviado, "telefono": cliente.telefono}
