"""
Servicio de gestión de inventario.
Control de stock, alertas y reportes de productos/servicios.
"""
import os
import logging
from typing import List, Optional, Dict, Any
from datetime import datetime, timedelta
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from app.models.database import Inventario, Cita, EstadoCita
from app.services.whatsapp import enviar_mensaje_texto

logger = logging.getLogger(__name__)

TELEFONO_DUENO = os.getenv("TELEFONO_DUENO", "")


async def verificar_stock_bajo(db: AsyncSession) -> List[Inventario]:
    """
    Verifica qué productos tienen stock por debajo del mínimo.
    Excluye servicios (stock = -1).

    Returns:
        Lista de productos con stock bajo
    """
    try:
        resultado = await db.execute(
            select(Inventario).where(
                Inventario.activo == True,
                Inventario.stock >= 0,  # Excluir servicios sin stock
                Inventario.stock <= Inventario.stock_minimo,
            )
        )
        return resultado.scalars().all()
    except Exception as e:
        logger.error(f"Error al verificar stock bajo: {e}")
        return []


async def alertar_stock_bajo(db: AsyncSession) -> int:
    """
    Verifica el stock y envía alerta por WhatsApp al dueño si hay productos bajos.

    Returns:
        Número de alertas enviadas
    """
    productos_bajos = await verificar_stock_bajo(db)

    if not productos_bajos:
        return 0

    if not TELEFONO_DUENO:
        logger.warning("No hay teléfono del dueño configurado para alertas de stock")
        return 0

    # Construir mensaje de alerta
    lista_productos = "\n".join(
        [
            f"• {p.nombre}: {p.stock} unidades (mínimo: {p.stock_minimo})"
            for p in productos_bajos
        ]
    )
    mensaje = (
        f"⚠️ *Alerta de Stock Bajo*\n\n"
        f"Los siguientes productos necesitan reabastecimiento:\n\n"
        f"{lista_productos}\n\n"
        f"Por favor realiza el pedido a la brevedad."
    )

    enviado = await enviar_mensaje_texto(TELEFONO_DUENO, mensaje)
    if enviado:
        logger.info(f"Alerta de stock enviada al dueño: {len(productos_bajos)} productos bajos")
        return len(productos_bajos)

    return 0


async def actualizar_stock(
    db: AsyncSession,
    producto_id: int,
    cantidad: int,
    operacion: str = "restar",
) -> bool:
    """
    Actualiza el stock de un producto.

    Args:
        producto_id: ID del producto
        cantidad: Cantidad a sumar o restar
        operacion: "sumar" o "restar"

    Returns:
        True si la operación fue exitosa
    """
    try:
        resultado = await db.execute(
            select(Inventario).where(Inventario.id == producto_id)
        )
        producto = resultado.scalar_one_or_none()

        if not producto:
            logger.error(f"Producto {producto_id} no encontrado")
            return False

        # Servicios (stock=-1) no tienen stock físico
        if producto.stock == -1:
            return True

        if operacion == "restar":
            nuevo_stock = max(0, producto.stock - cantidad)
        else:
            nuevo_stock = producto.stock + cantidad

        producto.stock = nuevo_stock
        await db.commit()

        # Verificar si quedó bajo el mínimo
        if nuevo_stock <= producto.stock_minimo and TELEFONO_DUENO:
            mensaje_alerta = (
                f"⚠️ Stock bajo para *{producto.nombre}*: "
                f"quedaron {nuevo_stock} unidades (mínimo: {producto.stock_minimo})"
            )
            await enviar_mensaje_texto(TELEFONO_DUENO, mensaje_alerta)

        return True
    except Exception as e:
        logger.error(f"Error al actualizar stock del producto {producto_id}: {e}")
        await db.rollback()
        return False


async def obtener_catalogo_para_ia(db: AsyncSession) -> str:
    """
    Genera un texto con el catálogo de productos/servicios activos para que Claude lo use.

    Returns:
        Texto formateado con todos los servicios y precios
    """
    try:
        resultado = await db.execute(
            select(Inventario).where(Inventario.activo == True).order_by(Inventario.categoria, Inventario.nombre)
        )
        productos = resultado.scalars().all()

        if not productos:
            return "No hay servicios disponibles en este momento."

        # Agrupar por categoría
        categorias: Dict[str, List[Inventario]] = {}
        for p in productos:
            cat = p.categoria or "General"
            if cat not in categorias:
                categorias[cat] = []
            categorias[cat].append(p)

        # Construir texto del catálogo
        lineas = []
        for categoria, items in categorias.items():
            lineas.append(f"\n📂 {categoria}:")
            for item in items:
                disponibilidad = ""
                if item.stock == -1:
                    disponibilidad = " (servicio disponible)"
                elif item.stock > 0:
                    disponibilidad = f" (stock: {item.stock})"
                else:
                    disponibilidad = " (agotado)"

                duracion = f" - {item.duracion_minutos} min" if item.duracion_minutos else ""
                lineas.append(
                    f"  • {item.nombre}: ${item.precio:.2f} MXN{duracion}{disponibilidad}"
                )
                if item.descripcion:
                    lineas.append(f"    {item.descripcion}")

        return "\n".join(lineas)
    except Exception as e:
        logger.error(f"Error al obtener catálogo para IA: {e}")
        return "Catálogo no disponible en este momento."


async def obtener_estadisticas_inventario(db: AsyncSession) -> Dict[str, Any]:
    """
    Genera estadísticas del inventario para el reporte semanal.

    Returns:
        Diccionario con estadísticas del inventario
    """
    try:
        # Total de productos activos
        total_res = await db.execute(
            select(func.count(Inventario.id)).where(Inventario.activo == True)
        )
        total = total_res.scalar() or 0

        # Valor total del inventario (solo productos físicos)
        valor_res = await db.execute(
            select(func.sum(Inventario.precio * Inventario.stock)).where(
                Inventario.activo == True,
                Inventario.stock > 0,
            )
        )
        valor_total = valor_res.scalar() or 0.0

        # Productos con stock bajo
        bajos = await verificar_stock_bajo(db)

        # Servicio más reservado del mes
        fecha_inicio_mes = datetime.utcnow().replace(day=1, hour=0, minute=0, second=0)
        top_servicio_res = await db.execute(
            select(Inventario.nombre, func.count(Cita.id).label("total"))
            .join(Cita, Cita.servicio_id == Inventario.id)
            .where(
                Cita.fecha >= fecha_inicio_mes,
                Cita.estado != EstadoCita.CANCELADA,
            )
            .group_by(Inventario.nombre)
            .order_by(func.count(Cita.id).desc())
            .limit(1)
        )
        top_servicio = top_servicio_res.first()

        return {
            "total_productos": total,
            "valor_inventario": round(valor_total, 2),
            "productos_stock_bajo": len(bajos),
            "nombres_stock_bajo": [p.nombre for p in bajos],
            "servicio_mas_vendido": top_servicio.nombre if top_servicio else "N/A",
        }
    except Exception as e:
        logger.error(f"Error al calcular estadísticas de inventario: {e}")
        return {"error": str(e)}
