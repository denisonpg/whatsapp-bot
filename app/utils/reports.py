"""
Utilidades para generar reportes y estadísticas del negocio.
Integra datos de BD para reportes diarios, semanales y mensuales.
"""
import logging
from typing import Dict, Any, List, Optional
from datetime import datetime, timedelta
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_, desc
from app.models.database import (
    Cita, Pago, Cliente, Empleado, Inventario, Comision,
    EstadoCita, EstadoPago
)

logger = logging.getLogger(__name__)


async def generar_estadisticas_periodo(
    db: AsyncSession,
    fecha_inicio: datetime,
    fecha_fin: datetime,
) -> Dict[str, Any]:
    """
    Calcula las estadísticas completas de un período.

    Returns:
        Diccionario con todas las métricas del período
    """
    try:
        # ---- INGRESOS ----
        ingresos_res = await db.execute(
            select(func.sum(Pago.monto)).where(
                and_(
                    Pago.fecha >= fecha_inicio,
                    Pago.fecha <= fecha_fin,
                    Pago.estado == EstadoPago.PAGADO,
                )
            )
        )
        total_ingresos = ingresos_res.scalar() or 0.0

        # ---- CITAS ----
        citas_total_res = await db.execute(
            select(func.count(Cita.id)).where(
                and_(Cita.fecha >= fecha_inicio, Cita.fecha <= fecha_fin)
            )
        )
        total_citas = citas_total_res.scalar() or 0

        citas_completadas_res = await db.execute(
            select(func.count(Cita.id)).where(
                and_(
                    Cita.fecha >= fecha_inicio,
                    Cita.fecha <= fecha_fin,
                    Cita.estado == EstadoCita.COMPLETADA,
                )
            )
        )
        citas_completadas = citas_completadas_res.scalar() or 0

        citas_canceladas_res = await db.execute(
            select(func.count(Cita.id)).where(
                and_(
                    Cita.fecha >= fecha_inicio,
                    Cita.fecha <= fecha_fin,
                    Cita.estado == EstadoCita.CANCELADA,
                )
            )
        )
        citas_canceladas = citas_canceladas_res.scalar() or 0

        # ---- COMISIONES ----
        comisiones_res = await db.execute(
            select(func.sum(Comision.monto)).where(
                and_(
                    Comision.fecha >= fecha_inicio,
                    Comision.fecha <= fecha_fin,
                )
            )
        )
        comisiones_totales = comisiones_res.scalar() or 0.0

        # ---- MEJOR CLIENTE ----
        mejor_cliente_res = await db.execute(
            select(Cliente.nombre, func.sum(Pago.monto).label("total"))
            .join(Pago, Pago.cliente_id == Cliente.id)
            .where(
                and_(
                    Pago.fecha >= fecha_inicio,
                    Pago.fecha <= fecha_fin,
                    Pago.estado == EstadoPago.PAGADO,
                )
            )
            .group_by(Cliente.nombre)
            .order_by(desc("total"))
            .limit(1)
        )
        mejor_cliente = mejor_cliente_res.first()

        # ---- SERVICIO MÁS VENDIDO ----
        servicio_top_res = await db.execute(
            select(Inventario.nombre, func.count(Cita.id).label("total"))
            .join(Cita, Cita.servicio_id == Inventario.id)
            .where(
                and_(
                    Cita.fecha >= fecha_inicio,
                    Cita.fecha <= fecha_fin,
                    Cita.estado != EstadoCita.CANCELADA,
                )
            )
            .group_by(Inventario.nombre)
            .order_by(desc("total"))
            .limit(1)
        )
        servicio_top = servicio_top_res.first()

        # ---- DÍAS MÁS OCUPADOS ----
        dias_res = await db.execute(
            select(
                func.date_trunc("day", Cita.fecha).label("dia"),
                func.count(Cita.id).label("total"),
            )
            .where(
                and_(
                    Cita.fecha >= fecha_inicio,
                    Cita.fecha <= fecha_fin,
                )
            )
            .group_by("dia")
            .order_by(desc("total"))
            .limit(3)
        )
        dias_ocupados_raw = dias_res.all()
        dias_mas_ocupados = [
            row.dia.strftime("%A %d/%m") if hasattr(row.dia, "strftime") else str(row.dia)
            for row in dias_ocupados_raw
        ]

        # ---- CALIFICACIÓN PROMEDIO ----
        calificacion_res = await db.execute(
            select(func.avg(Cita.calificacion)).where(
                and_(
                    Cita.fecha >= fecha_inicio,
                    Cita.fecha <= fecha_fin,
                    Cita.calificacion.isnot(None),
                )
            )
        )
        calificacion_promedio = calificacion_res.scalar() or 0.0

        # ---- NUEVOS CLIENTES ----
        nuevos_clientes_res = await db.execute(
            select(func.count(Cliente.id)).where(
                and_(
                    Cliente.fecha_registro >= fecha_inicio,
                    Cliente.fecha_registro <= fecha_fin,
                )
            )
        )
        nuevos_clientes = nuevos_clientes_res.scalar() or 0

        return {
            "total_ingresos": round(total_ingresos, 2),
            "total_citas": total_citas,
            "citas_completadas": citas_completadas,
            "citas_canceladas": citas_canceladas,
            "tasa_completion": round((citas_completadas / total_citas * 100) if total_citas > 0 else 0, 1),
            "comisiones_totales": round(comisiones_totales, 2),
            "mejor_cliente": mejor_cliente.nombre if mejor_cliente else "N/A",
            "mejor_cliente_monto": round(mejor_cliente[1], 2) if mejor_cliente else 0,
            "servicio_mas_vendido": servicio_top.nombre if servicio_top else "N/A",
            "servicio_mas_vendido_cantidad": servicio_top[1] if servicio_top else 0,
            "dias_mas_ocupados": dias_mas_ocupados,
            "calificacion_promedio": round(calificacion_promedio, 1),
            "nuevos_clientes": nuevos_clientes,
            "periodo_inicio": fecha_inicio.strftime("%d/%m/%Y"),
            "periodo_fin": fecha_fin.strftime("%d/%m/%Y"),
        }

    except Exception as e:
        logger.error(f"Error al generar estadísticas del período: {e}")
        return {
            "total_ingresos": 0,
            "total_citas": 0,
            "citas_completadas": 0,
            "citas_canceladas": 0,
            "tasa_completion": 0,
            "comisiones_totales": 0,
            "mejor_cliente": "N/A",
            "servicio_mas_vendido": "N/A",
            "dias_mas_ocupados": [],
            "calificacion_promedio": 0,
            "nuevos_clientes": 0,
            "error": str(e),
        }


async def obtener_pagos_periodo(
    db: AsyncSession,
    fecha_inicio: datetime,
    fecha_fin: datetime,
) -> List[Dict[str, Any]]:
    """
    Obtiene la lista de pagos en un período con datos del cliente.

    Returns:
        Lista de diccionarios con datos de cada pago
    """
    try:
        resultado = await db.execute(
            select(Pago, Cliente.nombre.label("cliente_nombre"))
            .join(Cliente, Pago.cliente_id == Cliente.id)
            .where(
                and_(
                    Pago.fecha >= fecha_inicio,
                    Pago.fecha <= fecha_fin,
                )
            )
            .order_by(Pago.fecha.desc())
        )
        filas = resultado.all()

        pagos = []
        for pago, cliente_nombre in filas:
            pagos.append({
                "id": pago.id,
                "fecha": pago.fecha.isoformat() if pago.fecha else "",
                "cliente_nombre": cliente_nombre,
                "concepto": pago.concepto or "",
                "monto": pago.monto,
                "metodo": pago.metodo.value if pago.metodo else "",
                "estado": pago.estado.value if pago.estado else "",
            })

        return pagos
    except Exception as e:
        logger.error(f"Error al obtener pagos del período: {e}")
        return []


async def obtener_ranking_clientes(
    db: AsyncSession,
    limite: int = 10,
    mes: Optional[int] = None,
    anio: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """
    Genera ranking de mejores clientes por gasto.

    Args:
        limite: Número máximo de clientes en el ranking
        mes: Mes a filtrar (None = todos)
        anio: Año a filtrar (None = todos)

    Returns:
        Lista de clientes ordenados por gasto total
    """
    try:
        query = (
            select(
                Cliente.id,
                Cliente.nombre,
                Cliente.telefono,
                func.sum(Pago.monto).label("total_gastado"),
                func.count(Cita.id).label("total_citas"),
            )
            .join(Pago, Pago.cliente_id == Cliente.id)
            .outerjoin(Cita, Cita.cliente_id == Cliente.id)
            .where(Pago.estado == EstadoPago.PAGADO)
        )

        if mes and anio:
            query = query.where(
                and_(
                    func.extract("month", Pago.fecha) == mes,
                    func.extract("year", Pago.fecha) == anio,
                )
            )
        elif anio:
            query = query.where(func.extract("year", Pago.fecha) == anio)

        query = query.group_by(Cliente.id, Cliente.nombre, Cliente.telefono)
        query = query.order_by(desc("total_gastado")).limit(limite)

        resultado = await db.execute(query)
        filas = resultado.all()

        return [
            {
                "posicion": i + 1,
                "id": fila.id,
                "nombre": fila.nombre,
                "telefono": fila.telefono,
                "total_gastado": round(fila.total_gastado or 0, 2),
                "total_citas": fila.total_citas or 0,
            }
            for i, fila in enumerate(filas)
        ]
    except Exception as e:
        logger.error(f"Error al obtener ranking de clientes: {e}")
        return []


async def calcular_comisiones_empleado(
    db: AsyncSession,
    empleado_id: int,
    fecha_inicio: datetime,
    fecha_fin: datetime,
) -> Dict[str, Any]:
    """
    Calcula las comisiones de un empleado en un período.

    Returns:
        Diccionario con total de comisiones y detalle
    """
    try:
        resultado = await db.execute(
            select(Comision).where(
                and_(
                    Comision.empleado_id == empleado_id,
                    Comision.fecha >= fecha_inicio,
                    Comision.fecha <= fecha_fin,
                )
            )
        )
        comisiones = resultado.scalars().all()

        total = sum(c.monto for c in comisiones)
        total_pagadas = sum(c.monto for c in comisiones if c.pagada)
        total_pendientes = total - total_pagadas

        return {
            "empleado_id": empleado_id,
            "total_comisiones": round(total, 2),
            "comisiones_pagadas": round(total_pagadas, 2),
            "comisiones_pendientes": round(total_pendientes, 2),
            "cantidad_transacciones": len(comisiones),
            "periodo": f"{fecha_inicio.strftime('%d/%m/%Y')} - {fecha_fin.strftime('%d/%m/%Y')}",
        }
    except Exception as e:
        logger.error(f"Error al calcular comisiones del empleado {empleado_id}: {e}")
        return {"error": str(e)}


def fechas_semana_actual() -> tuple[datetime, datetime]:
    """Retorna el inicio y fin de la semana actual (lunes a domingo)"""
    hoy = datetime.utcnow()
    inicio_semana = hoy - timedelta(days=hoy.weekday())
    inicio_semana = inicio_semana.replace(hour=0, minute=0, second=0, microsecond=0)
    fin_semana = inicio_semana + timedelta(days=6, hours=23, minutes=59, seconds=59)
    return inicio_semana, fin_semana


def fechas_mes_actual() -> tuple[datetime, datetime]:
    """Retorna el inicio y fin del mes actual"""
    hoy = datetime.utcnow()
    inicio_mes = hoy.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    # Calcular último día del mes
    if hoy.month == 12:
        fin_mes = hoy.replace(year=hoy.year + 1, month=1, day=1) - timedelta(seconds=1)
    else:
        fin_mes = hoy.replace(month=hoy.month + 1, day=1) - timedelta(seconds=1)
    return inicio_mes, fin_mes
