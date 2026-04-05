"""
Router de Contabilidad: pagos, comisiones, facturas y reportes financieros.
"""
import os
import logging
from typing import List, Optional
from datetime import datetime, timedelta
from fastapi import APIRouter, Depends, HTTPException, Query, Response, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_

from app.models.database import (
    get_db, Pago, Cliente, Cita, Empleado, Comision, Configuracion,
    EstadoPago, MetodoPago
)
from app.models.pydantic_models import PagoCreate, PagoUpdate, PagoResponse, ReporteRequest
from app.services.pagos import (
    crear_link_pago, verificar_webhook_stripe, obtener_pago, reembolsar_pago
)
from app.services import whatsapp
from app.utils.pdf import generar_factura_pdf, generar_reporte_contable_pdf
from app.utils.reports import (
    generar_estadisticas_periodo, obtener_pagos_periodo,
    fechas_semana_actual, fechas_mes_actual
)

logger = logging.getLogger(__name__)
router = APIRouter()

BASE_URL = os.getenv("BASE_URL", "https://mi-api.onrender.com")
FACTURA_UPLOAD_URL = os.getenv("FACTURA_UPLOAD_URL", BASE_URL + "/static/facturas")


@router.post("", response_model=PagoResponse, status_code=201)
async def crear_pago(
    datos: PagoCreate,
    db: AsyncSession = Depends(get_db),
):
    """
    Registra un nuevo pago. Si el método es STRIPE, genera el link automáticamente.
    """
    # Verificar cliente
    cliente_res = await db.execute(select(Cliente).where(Cliente.id == datos.cliente_id))
    cliente = cliente_res.scalar_one_or_none()
    if not cliente:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")

    nuevo_pago = Pago(
        cliente_id=datos.cliente_id,
        cita_id=datos.cita_id,
        monto=datos.monto,
        metodo=datos.metodo,
        concepto=datos.concepto,
        estado=EstadoPago.PENDIENTE,
    )
    db.add(nuevo_pago)
    await db.flush()

    # Si es Stripe, generar link automáticamente
    if datos.metodo == MetodoPago.STRIPE:
        resultado_stripe = await crear_link_pago(
            monto=datos.monto,
            concepto=datos.concepto or "Servicio",
            cliente_nombre=cliente.nombre,
            cliente_email=cliente.email,
            metadata={
                "pago_id": str(nuevo_pago.id),
                "cliente_id": str(cliente.id),
                "cita_id": str(datos.cita_id) if datos.cita_id else "",
            },
        )
        if resultado_stripe:
            nuevo_pago.stripe_link = resultado_stripe["url"]
        else:
            # Notificar al dueño si Stripe falla
            dueno_tel = os.getenv("TELEFONO_DUENO", "")
            if dueno_tel:
                await whatsapp.enviar_mensaje_texto(
                    dueno_tel,
                    f"⚠️ Error: No se pudo generar link de pago Stripe para {cliente.nombre} (${datos.monto:,.2f})"
                )

    await db.commit()
    await db.refresh(nuevo_pago)
    return nuevo_pago


@router.get("", response_model=List[PagoResponse])
async def listar_pagos(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    estado: Optional[str] = Query(None),
    cliente_id: Optional[int] = Query(None),
    fecha_desde: Optional[datetime] = Query(None),
    fecha_hasta: Optional[datetime] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Lista pagos con filtros opcionales"""
    query = select(Pago)

    if estado:
        query = query.where(Pago.estado == estado)
    if cliente_id:
        query = query.where(Pago.cliente_id == cliente_id)
    if fecha_desde:
        query = query.where(Pago.fecha >= fecha_desde)
    if fecha_hasta:
        query = query.where(Pago.fecha <= fecha_hasta)

    query = query.order_by(Pago.fecha.desc()).offset(skip).limit(limit)
    resultado = await db.execute(query)
    return resultado.scalars().all()


@router.get("/pendientes", response_model=List[PagoResponse])
async def pagos_pendientes(db: AsyncSession = Depends(get_db)):
    """Lista todos los pagos pendientes"""
    resultado = await db.execute(
        select(Pago).where(Pago.estado == EstadoPago.PENDIENTE).order_by(Pago.fecha.desc())
    )
    return resultado.scalars().all()


@router.post("/recordatorio-pagos")
async def enviar_recordatorios_pago(db: AsyncSession = Depends(get_db)):
    """Envía recordatorios de pago a todos los clientes con pagos pendientes"""
    resultado = await db.execute(
        select(Pago, Cliente.nombre, Cliente.telefono, Cliente.idioma)
        .join(Cliente, Pago.cliente_id == Cliente.id)
        .where(Pago.estado == EstadoPago.PENDIENTE)
    )
    filas = resultado.all()
    enviados = 0

    for pago, nombre, telefono, idioma in filas:
        msg_map = {
            "es": (
                f"💰 Recordatorio de pago pendiente, {nombre}.\n\n"
                f"Tienes un saldo pendiente de *${pago.monto:,.2f} MXN*"
                f"{' por ' + pago.concepto if pago.concepto else ''}.\n\n"
                f"{pago.stripe_link or 'Contáctanos para regularizar tu cuenta.'}"
            ),
            "en": (
                f"💰 Payment reminder, {nombre}.\n\n"
                f"You have a pending balance of *${pago.monto:,.2f} MXN*"
                f"{' for ' + pago.concepto if pago.concepto else ''}.\n\n"
                f"{pago.stripe_link or 'Contact us to settle your account.'}"
            ),
        }
        if await whatsapp.enviar_mensaje_texto(telefono, msg_map.get(idioma, msg_map["es"])):
            enviados += 1

    return {"recordatorios_enviados": enviados, "total_pendientes": len(filas)}


@router.post("/stripe-webhook")
async def stripe_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    """
    Webhook de Stripe para procesar pagos confirmados.
    Actualiza el estado del pago y genera la factura en PDF automáticamente.
    """
    payload = await request.body()
    firma = request.headers.get("Stripe-Signature", "")

    evento = verificar_webhook_stripe(payload, firma)
    if not evento:
        raise HTTPException(status_code=400, detail="Firma de Stripe inválida")

    if evento.type == "checkout.session.completed":
        sesion = evento.data.object
        pago_id = sesion.metadata.get("pago_id")

        if pago_id:
            pago_res = await db.execute(select(Pago).where(Pago.id == int(pago_id)))
            pago = pago_res.scalar_one_or_none()

            if pago:
                pago.estado = EstadoPago.PAGADO
                pago.stripe_payment_intent = sesion.payment_intent
                pago.metodo = MetodoPago.STRIPE

                # Calcular comisión del empleado si hay cita asociada
                if pago.cita_id:
                    await _calcular_comision(db, pago)

                await db.commit()

                # Generar y enviar factura en PDF
                await _generar_y_enviar_factura(db, pago)

    elif evento.type == "payment_intent.payment_failed":
        pi = evento.data.object
        # Buscar pago por payment_intent
        pago_res = await db.execute(
            select(Pago).where(Pago.stripe_payment_intent == pi.id)
        )
        pago = pago_res.scalar_one_or_none()
        if pago:
            pago.estado = EstadoPago.FALLIDO
            await db.commit()

    return {"status": "ok"}


@router.get("/{pago_id}", response_model=PagoResponse)
async def obtener_pago_endpoint(pago_id: int, db: AsyncSession = Depends(get_db)):
    """Obtiene los detalles de un pago"""
    resultado = await db.execute(select(Pago).where(Pago.id == pago_id))
    pago = resultado.scalar_one_or_none()
    if not pago:
        raise HTTPException(status_code=404, detail="Pago no encontrado")
    return pago


@router.post("/{pago_id}/reembolsar")
async def reembolsar_pago_endpoint(
    pago_id: int,
    monto_parcial: Optional[float] = Query(None, description="Monto parcial a reembolsar"),
    db: AsyncSession = Depends(get_db),
):
    """Reembolsa un pago completo o parcial"""
    resultado = await db.execute(select(Pago).where(Pago.id == pago_id))
    pago = resultado.scalar_one_or_none()
    if not pago:
        raise HTTPException(status_code=404, detail="Pago no encontrado")

    if pago.estado != EstadoPago.PAGADO:
        raise HTTPException(status_code=400, detail="Solo se pueden reembolsar pagos completados")

    if not pago.stripe_payment_intent:
        raise HTTPException(status_code=400, detail="No hay Payment Intent de Stripe asociado")

    exito = await reembolsar_pago(pago.stripe_payment_intent, monto_parcial)
    if exito:
        pago.estado = EstadoPago.REEMBOLSADO
        await db.commit()
        return {"mensaje": "Reembolso procesado exitosamente", "pago_id": pago_id}
    else:
        raise HTTPException(status_code=500, detail="Error al procesar el reembolso en Stripe")


@router.get("/reportes/diario")
async def reporte_diario(
    fecha: Optional[datetime] = Query(None, description="Fecha del reporte (default: hoy)"),
    pdf: bool = Query(False, description="Descargar como PDF"),
    db: AsyncSession = Depends(get_db),
):
    """Genera el reporte diario de ingresos y citas"""
    dia = fecha or datetime.utcnow()
    inicio = dia.replace(hour=0, minute=0, second=0, microsecond=0)
    fin = dia.replace(hour=23, minute=59, second=59, microsecond=999999)

    stats = await generar_estadisticas_periodo(db, inicio, fin)
    stats["tipo"] = "diario"
    stats["fecha"] = dia.strftime("%d/%m/%Y")

    if pdf:
        config_res = await db.execute(select(Configuracion).limit(1))
        config = config_res.scalar_one_or_none()
        pagos = await obtener_pagos_periodo(db, inicio, fin)
        pdf_bytes = generar_reporte_contable_pdf(
            nombre_negocio=config.nombre_negocio if config else "Mi Negocio",
            periodo=f"Reporte Diario - {dia.strftime('%d/%m/%Y')}",
            datos=stats,
            pagos=pagos,
        )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f"attachment; filename=reporte_diario_{dia.strftime('%Y%m%d')}.pdf"},
        )

    return stats


@router.get("/reportes/semanal")
async def reporte_semanal(
    pdf: bool = Query(False),
    audio: bool = Query(False, description="Generar y enviar reporte de voz"),
    db: AsyncSession = Depends(get_db),
):
    """Genera el reporte semanal. Puede enviar como audio de voz por WhatsApp."""
    inicio, fin = fechas_semana_actual()
    stats = await generar_estadisticas_periodo(db, inicio, fin)
    stats["tipo"] = "semanal"

    if audio:
        await _enviar_reporte_audio(db, stats, inicio, fin)

    if pdf:
        config_res = await db.execute(select(Configuracion).limit(1))
        config = config_res.scalar_one_or_none()
        pagos = await obtener_pagos_periodo(db, inicio, fin)
        pdf_bytes = generar_reporte_contable_pdf(
            nombre_negocio=config.nombre_negocio if config else "Mi Negocio",
            periodo=f"Semana del {inicio.strftime('%d/%m/%Y')} al {fin.strftime('%d/%m/%Y')}",
            datos=stats,
            pagos=pagos,
        )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": "attachment; filename=reporte_semanal.pdf"},
        )

    return stats


@router.get("/reportes/mensual")
async def reporte_mensual(
    pdf: bool = Query(False),
    db: AsyncSession = Depends(get_db),
):
    """Genera el reporte mensual completo"""
    inicio, fin = fechas_mes_actual()
    stats = await generar_estadisticas_periodo(db, inicio, fin)
    stats["tipo"] = "mensual"

    if pdf:
        config_res = await db.execute(select(Configuracion).limit(1))
        config = config_res.scalar_one_or_none()
        pagos = await obtener_pagos_periodo(db, inicio, fin)
        pdf_bytes = generar_reporte_contable_pdf(
            nombre_negocio=config.nombre_negocio if config else "Mi Negocio",
            periodo=f"Mes {inicio.strftime('%B %Y')}",
            datos=stats,
            pagos=pagos,
        )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": "attachment; filename=reporte_mensual.pdf"},
        )

    return stats


@router.get("/comisiones/{empleado_id}")
async def comisiones_empleado(
    empleado_id: int,
    fecha_desde: Optional[datetime] = Query(None),
    fecha_hasta: Optional[datetime] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Obtiene las comisiones de un empleado en un período"""
    from app.utils.reports import calcular_comisiones_empleado

    inicio = fecha_desde or datetime.utcnow().replace(day=1, hour=0, minute=0)
    fin = fecha_hasta or datetime.utcnow()

    return await calcular_comisiones_empleado(db, empleado_id, inicio, fin)


# ==================== FUNCIONES AUXILIARES ====================

async def _calcular_comision(db: AsyncSession, pago: Pago):
    """Calcula y registra la comisión del empleado asociado a una cita"""
    try:
        if not pago.cita_id:
            return

        cita_res = await db.execute(select(Cita).where(Cita.id == pago.cita_id))
        cita = cita_res.scalar_one_or_none()

        if not cita or not cita.empleado_id:
            return

        emp_res = await db.execute(select(Empleado).where(Empleado.id == cita.empleado_id))
        empleado = emp_res.scalar_one_or_none()

        if not empleado or empleado.porcentaje_comision <= 0:
            return

        monto_comision = pago.monto * (empleado.porcentaje_comision / 100)
        comision = Comision(
            empleado_id=empleado.id,
            pago_id=pago.id,
            porcentaje=empleado.porcentaje_comision,
            monto=monto_comision,
        )
        db.add(comision)
    except Exception as e:
        logger.error(f"Error al calcular comisión para pago {pago.id}: {e}")


async def _generar_y_enviar_factura(db: AsyncSession, pago: Pago):
    """Genera la factura PDF y la envía al cliente por WhatsApp"""
    try:
        cliente_res = await db.execute(select(Cliente).where(Cliente.id == pago.cliente_id))
        cliente = cliente_res.scalar_one_or_none()
        if not cliente:
            return

        config_res = await db.execute(select(Configuracion).limit(1))
        config = config_res.scalar_one_or_none()
        nombre_negocio = config.nombre_negocio if config else "Mi Negocio"

        # Generar PDF en memoria
        numero_factura = f"FAC-{datetime.utcnow().year}-{pago.id:05d}"
        pdf_bytes = generar_factura_pdf(
            numero_factura=numero_factura,
            nombre_negocio=nombre_negocio,
            cliente_nombre=cliente.nombre,
            cliente_email=cliente.email,
            concepto=pago.concepto or "Servicio",
            monto=pago.monto,
            fecha=pago.fecha,
            metodo_pago=pago.metodo.value if pago.metodo else "stripe",
            pago_id=pago.id,
        )

        # Guardar PDF localmente (en producción se subiría a Supabase Storage)
        import aiofiles
        os.makedirs("static/facturas", exist_ok=True)
        ruta_pdf = f"static/facturas/factura_{pago.id}.pdf"
        async with aiofiles.open(ruta_pdf, "wb") as f:
            await f.write(pdf_bytes)

        url_factura = f"{BASE_URL}/{ruta_pdf}"
        pago.factura_pdf = url_factura

        # Enviar factura al cliente por WhatsApp
        msg_map = {
            "es": f"✅ ¡Pago recibido! Aquí está tu factura:\n\n📄 {url_factura}",
            "en": f"✅ Payment received! Here's your invoice:\n\n📄 {url_factura}",
            "pt": f"✅ Pagamento recebido! Aqui está sua fatura:\n\n📄 {url_factura}",
        }
        await whatsapp.enviar_mensaje_texto(
            cliente.telefono,
            msg_map.get(cliente.idioma, msg_map["es"])
        )
        pago.factura_enviada = True
        await db.commit()

    except Exception as e:
        logger.error(f"Error al generar/enviar factura para pago {pago.id}: {e}")


async def _enviar_reporte_audio(db: AsyncSession, stats: dict, inicio: datetime, fin: datetime):
    """Genera y envía el reporte semanal como nota de voz al dueño"""
    from app.services.claude_ai import generar_reporte_voz
    from app.services.elevenlabs import generar_audio_reporte

    dueno_tel = os.getenv("TELEFONO_DUENO", "")
    if not dueno_tel:
        return

    try:
        config_res = await db.execute(select(Configuracion).limit(1))
        config = config_res.scalar_one_or_none()
        nombre_negocio = config.nombre_negocio if config else "Mi Negocio"

        periodo = f"semana del {inicio.strftime('%d/%m')} al {fin.strftime('%d/%m/%Y')}"
        texto_reporte = await generar_reporte_voz(stats, nombre_negocio, periodo)

        audio = await generar_audio_reporte(texto_reporte)
        if audio:
            await whatsapp.enviar_audio(dueno_tel, audio, "reporte_semanal.mp3")
        else:
            # Fallback: enviar como texto
            await whatsapp.enviar_mensaje_texto(dueno_tel, f"📊 Reporte semanal:\n\n{texto_reporte}")

    except Exception as e:
        logger.error(f"Error al enviar reporte de audio: {e}")
