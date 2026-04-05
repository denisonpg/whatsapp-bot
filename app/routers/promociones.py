"""
Router de Promociones programables por fecha.
Permite crear campañas que se envían automáticamente en una fecha específica.
"""
import logging
from typing import List, Optional
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from pydantic import BaseModel, Field

from app.models.database import get_db, Promocion, Cliente
from app.services.whatsapp import enviar_mensaje_texto

logger = logging.getLogger(__name__)
router = APIRouter()


# ==================== MODELOS PYDANTIC ====================

class PromocionCreate(BaseModel):
    nombre: str = Field(..., min_length=2, max_length=200)
    mensaje: str = Field(..., min_length=5)
    fecha_envio: datetime
    clientes_ids: Optional[List[int]] = None  # None = todos
    descuento_codigo: Optional[str] = None
    descuento_porcentaje: Optional[float] = Field(None, ge=0, le=100)


class PromocionUpdate(BaseModel):
    nombre: Optional[str] = None
    mensaje: Optional[str] = None
    fecha_envio: Optional[datetime] = None
    activa: Optional[bool] = None
    clientes_ids: Optional[List[int]] = None
    descuento_codigo: Optional[str] = None
    descuento_porcentaje: Optional[float] = None


class PromocionResponse(BaseModel):
    id: int
    nombre: str
    mensaje: str
    fecha_envio: datetime
    activa: bool
    enviada: bool
    total_enviados: int
    clientes_ids: Optional[List[int]] = None
    descuento_codigo: Optional[str] = None
    descuento_porcentaje: Optional[float] = None
    fecha_creacion: datetime

    class Config:
        from_attributes = True


# ==================== ENDPOINTS ====================

@router.post("", response_model=PromocionResponse, status_code=201)
async def crear_promocion(
    datos: PromocionCreate,
    db: AsyncSession = Depends(get_db),
):
    """
    Crea una nueva promoción programada.
    Se enviará automáticamente en la fecha indicada a todos los clientes
    (o a los clientes_ids especificados).
    """
    nueva = Promocion(**datos.model_dump())
    db.add(nueva)
    await db.commit()
    await db.refresh(nueva)
    return nueva


@router.get("", response_model=List[PromocionResponse])
async def listar_promociones(
    activa: Optional[bool] = Query(None),
    enviada: Optional[bool] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Lista todas las promociones con filtros opcionales"""
    query = select(Promocion)
    if activa is not None:
        query = query.where(Promocion.activa == activa)
    if enviada is not None:
        query = query.where(Promocion.enviada == enviada)
    query = query.order_by(Promocion.fecha_envio.desc())
    resultado = await db.execute(query)
    return resultado.scalars().all()


@router.get("/proximas", response_model=List[PromocionResponse])
async def proximas_promociones(db: AsyncSession = Depends(get_db)):
    """Lista promociones pendientes de enviar (fecha futura y activas)"""
    ahora = datetime.utcnow()
    resultado = await db.execute(
        select(Promocion).where(
            and_(
                Promocion.activa == True,
                Promocion.enviada == False,
                Promocion.fecha_envio >= ahora,
            )
        ).order_by(Promocion.fecha_envio.asc())
    )
    return resultado.scalars().all()


@router.get("/{promo_id}", response_model=PromocionResponse)
async def obtener_promocion(promo_id: int, db: AsyncSession = Depends(get_db)):
    """Obtiene una promoción por su ID"""
    resultado = await db.execute(select(Promocion).where(Promocion.id == promo_id))
    promo = resultado.scalar_one_or_none()
    if not promo:
        raise HTTPException(status_code=404, detail="Promoción no encontrada")
    return promo


@router.patch("/{promo_id}", response_model=PromocionResponse)
async def actualizar_promocion(
    promo_id: int,
    datos: PromocionUpdate,
    db: AsyncSession = Depends(get_db),
):
    """Actualiza una promoción (solo si no ha sido enviada)"""
    resultado = await db.execute(select(Promocion).where(Promocion.id == promo_id))
    promo = resultado.scalar_one_or_none()
    if not promo:
        raise HTTPException(status_code=404, detail="Promoción no encontrada")
    if promo.enviada:
        raise HTTPException(status_code=400, detail="No se puede modificar una promoción ya enviada")

    for campo, valor in datos.model_dump(exclude_unset=True).items():
        setattr(promo, campo, valor)

    await db.commit()
    await db.refresh(promo)
    return promo


@router.delete("/{promo_id}", status_code=204)
async def cancelar_promocion(promo_id: int, db: AsyncSession = Depends(get_db)):
    """Cancela (desactiva) una promoción pendiente"""
    resultado = await db.execute(select(Promocion).where(Promocion.id == promo_id))
    promo = resultado.scalar_one_or_none()
    if not promo:
        raise HTTPException(status_code=404, detail="Promoción no encontrada")
    if promo.enviada:
        raise HTTPException(status_code=400, detail="No se puede cancelar una promoción ya enviada")

    promo.activa = False
    await db.commit()


@router.post("/{promo_id}/enviar-ahora")
async def enviar_promocion_ahora(
    promo_id: int,
    db: AsyncSession = Depends(get_db),
):
    """
    Envía una promoción inmediatamente sin esperar la fecha programada.
    Útil para probar o para envíos de emergencia.
    """
    resultado = await db.execute(select(Promocion).where(Promocion.id == promo_id))
    promo = resultado.scalar_one_or_none()
    if not promo:
        raise HTTPException(status_code=404, detail="Promoción no encontrada")
    if promo.enviada:
        raise HTTPException(status_code=400, detail="Esta promoción ya fue enviada")

    # Obtener destinatarios
    if promo.clientes_ids:
        query = select(Cliente).where(
            Cliente.id.in_(promo.clientes_ids),
            Cliente.activo == True,
        )
    else:
        query = select(Cliente).where(Cliente.activo == True)

    clientes_res = await db.execute(query)
    clientes = clientes_res.scalars().all()

    # Construir mensaje con código de descuento si aplica
    mensaje_final = promo.mensaje
    if promo.descuento_codigo and promo.descuento_porcentaje:
        mensaje_final += f"\n\n🎁 Usa el código *{promo.descuento_codigo}* para obtener {promo.descuento_porcentaje:.0f}% de descuento."

    enviados = 0
    errores = 0
    for cliente in clientes:
        if await enviar_mensaje_texto(cliente.telefono, mensaje_final):
            enviados += 1
        else:
            errores += 1

        import asyncio
        await asyncio.sleep(0.3)  # Pausa para no saturar la API de Meta

    promo.enviada = True
    promo.total_enviados = enviados
    await db.commit()

    return {
        "mensaje": f"Promoción '{promo.nombre}' enviada",
        "total_clientes": len(clientes),
        "enviados": enviados,
        "errores": errores,
    }


@router.post("/vista-previa")
async def vista_previa_promocion(
    datos: PromocionCreate,
    db: AsyncSession = Depends(get_db),
):
    """
    Muestra una vista previa de cuántos clientes recibirán la promoción
    sin enviarla realmente.
    """
    if datos.clientes_ids:
        query = select(Cliente).where(
            Cliente.id.in_(datos.clientes_ids),
            Cliente.activo == True,
        )
    else:
        query = select(Cliente).where(Cliente.activo == True)

    clientes_res = await db.execute(query)
    clientes = clientes_res.scalars().all()

    return {
        "total_destinatarios": len(clientes),
        "mensaje_preview": datos.mensaje[:200] + ("..." if len(datos.mensaje) > 200 else ""),
        "fecha_envio": datos.fecha_envio.isoformat(),
        "primeros_destinatarios": [
            {"id": c.id, "nombre": c.nombre, "telefono": c.telefono[-4:].zfill(len(c.telefono))}
            for c in clientes[:5]
        ],
    }
