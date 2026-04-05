"""
Router de Inventario: CRUD de productos/servicios, alertas de stock y reportes.
"""
import logging
from typing import List, Optional
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.models.database import get_db, Inventario, Configuracion
from app.models.pydantic_models import InventarioCreate, InventarioUpdate, InventarioResponse
from app.services.inventory import (
    alertar_stock_bajo, verificar_stock_bajo,
    actualizar_stock, obtener_estadisticas_inventario
)
from app.utils.pdf import generar_reporte_inventario_pdf

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("", response_model=InventarioResponse, status_code=201)
async def crear_producto(
    datos: InventarioCreate,
    db: AsyncSession = Depends(get_db),
):
    """Crea un nuevo producto o servicio en el inventario"""
    nuevo = Inventario(**datos.model_dump())
    db.add(nuevo)
    await db.commit()
    await db.refresh(nuevo)
    # Calcular campo alerta_stock antes de retornar
    respuesta = InventarioResponse.model_validate(nuevo)
    respuesta.alerta_stock = nuevo.stock >= 0 and nuevo.stock <= nuevo.stock_minimo
    return respuesta


@router.get("", response_model=List[InventarioResponse])
async def listar_inventario(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    categoria: Optional[str] = Query(None),
    activo: Optional[bool] = Query(True),
    stock_bajo: Optional[bool] = Query(None, description="Filtrar solo productos con stock bajo"),
    db: AsyncSession = Depends(get_db),
):
    """Lista todos los productos/servicios con filtros opcionales"""
    query = select(Inventario)

    if activo is not None:
        query = query.where(Inventario.activo == activo)
    if categoria:
        query = query.where(Inventario.categoria == categoria)
    if stock_bajo:
        query = query.where(
            Inventario.stock >= 0,
            Inventario.stock <= Inventario.stock_minimo,
        )

    query = query.order_by(Inventario.categoria, Inventario.nombre).offset(skip).limit(limit)
    resultado = await db.execute(query)
    productos = resultado.scalars().all()

    respuesta = []
    for p in productos:
        item = InventarioResponse.model_validate(p)
        item.alerta_stock = p.stock >= 0 and p.stock <= p.stock_minimo
        respuesta.append(item)
    return respuesta


@router.get("/categorias")
async def listar_categorias(db: AsyncSession = Depends(get_db)):
    """Lista todas las categorías de productos activos"""
    from sqlalchemy import distinct
    resultado = await db.execute(
        select(distinct(Inventario.categoria)).where(
            Inventario.activo == True,
            Inventario.categoria.isnot(None),
        ).order_by(Inventario.categoria)
    )
    categorias = [row[0] for row in resultado.all()]
    return {"categorias": categorias}


@router.get("/estadisticas")
async def estadisticas_inventario(db: AsyncSession = Depends(get_db)):
    """Obtiene estadísticas generales del inventario"""
    stats = await obtener_estadisticas_inventario(db)
    return stats


@router.get("/stock-bajo", response_model=List[InventarioResponse])
async def productos_stock_bajo(db: AsyncSession = Depends(get_db)):
    """Lista productos con stock por debajo del mínimo"""
    productos = await verificar_stock_bajo(db)
    respuesta = []
    for p in productos:
        item = InventarioResponse.model_validate(p)
        item.alerta_stock = True
        respuesta.append(item)
    return respuesta


@router.post("/alertar-stock")
async def enviar_alerta_stock(db: AsyncSession = Depends(get_db)):
    """Verifica el stock y envía alerta por WhatsApp al dueño si hay productos bajos"""
    cantidad = await alertar_stock_bajo(db)
    return {"alertas_enviadas": cantidad}


@router.get("/reporte-pdf")
async def reporte_inventario_pdf(db: AsyncSession = Depends(get_db)):
    """Genera y descarga el reporte de inventario en PDF"""
    config_res = await db.execute(select(Configuracion).limit(1))
    config = config_res.scalar_one_or_none()
    nombre_negocio = config.nombre_negocio if config else "Mi Negocio"

    resultado = await db.execute(
        select(Inventario).where(Inventario.activo == True).order_by(Inventario.categoria, Inventario.nombre)
    )
    productos = resultado.scalars().all()
    productos_dict = [
        {
            "nombre": p.nombre,
            "categoria": p.categoria or "General",
            "precio": p.precio,
            "stock": p.stock,
            "stock_minimo": p.stock_minimo,
            "descripcion": p.descripcion or "",
        }
        for p in productos
    ]

    estadisticas = await obtener_estadisticas_inventario(db)

    try:
        pdf_bytes = generar_reporte_inventario_pdf(
            nombre_negocio=nombre_negocio,
            productos=productos_dict,
            estadisticas=estadisticas,
            fecha=datetime.utcnow(),
        )
        nombre_archivo = f"inventario_{datetime.utcnow().strftime('%Y%m%d')}.pdf"
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f"attachment; filename={nombre_archivo}"},
        )
    except Exception as e:
        logger.error(f"Error al generar reporte de inventario: {e}")
        raise HTTPException(status_code=500, detail="Error al generar el PDF")


@router.get("/{producto_id}", response_model=InventarioResponse)
async def obtener_producto(
    producto_id: int,
    db: AsyncSession = Depends(get_db),
):
    """Obtiene un producto por su ID"""
    resultado = await db.execute(select(Inventario).where(Inventario.id == producto_id))
    producto = resultado.scalar_one_or_none()
    if not producto:
        raise HTTPException(status_code=404, detail="Producto no encontrado")
    item = InventarioResponse.model_validate(producto)
    item.alerta_stock = producto.stock >= 0 and producto.stock <= producto.stock_minimo
    return item


@router.patch("/{producto_id}", response_model=InventarioResponse)
async def actualizar_producto(
    producto_id: int,
    datos: InventarioUpdate,
    db: AsyncSession = Depends(get_db),
):
    """Actualiza los datos de un producto o servicio"""
    resultado = await db.execute(select(Inventario).where(Inventario.id == producto_id))
    producto = resultado.scalar_one_or_none()
    if not producto:
        raise HTTPException(status_code=404, detail="Producto no encontrado")

    for campo, valor in datos.model_dump(exclude_unset=True).items():
        setattr(producto, campo, valor)

    await db.commit()
    await db.refresh(producto)
    item = InventarioResponse.model_validate(producto)
    item.alerta_stock = producto.stock >= 0 and producto.stock <= producto.stock_minimo
    return item


@router.post("/{producto_id}/stock")
async def ajustar_stock(
    producto_id: int,
    cantidad: int = Query(..., description="Cantidad a ajustar"),
    operacion: str = Query("sumar", description="sumar o restar"),
    db: AsyncSession = Depends(get_db),
):
    """Ajusta el stock de un producto (suma o resta)"""
    if operacion not in ("sumar", "restar"):
        raise HTTPException(status_code=400, detail="Operación debe ser 'sumar' o 'restar'")

    exito = await actualizar_stock(db, producto_id, abs(cantidad), operacion)
    if not exito:
        raise HTTPException(status_code=404, detail="Producto no encontrado o error al actualizar stock")

    resultado = await db.execute(select(Inventario).where(Inventario.id == producto_id))
    producto = resultado.scalar_one_or_none()
    return {
        "producto_id": producto_id,
        "stock_nuevo": producto.stock if producto else None,
        "operacion": operacion,
        "cantidad": cantidad,
    }


@router.delete("/{producto_id}", status_code=204)
async def eliminar_producto(
    producto_id: int,
    db: AsyncSession = Depends(get_db),
):
    """Desactiva un producto del inventario (soft delete)"""
    resultado = await db.execute(select(Inventario).where(Inventario.id == producto_id))
    producto = resultado.scalar_one_or_none()
    if not producto:
        raise HTTPException(status_code=404, detail="Producto no encontrado")

    producto.activo = False
    await db.commit()
