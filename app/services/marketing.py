"""
Servicio de marketing automatizado.
Campañas de seguimiento, cumpleaños, encuestas y referidos.
"""
import os
import asyncio
import logging
import random
import string
from typing import Optional, List
from datetime import datetime, timedelta
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, func
from app.models.database import (
    Cliente, Cita, Marketing, Configuracion,
    AsyncSessionLocal, EstadoCita, TipoMarketing
)
from app.services.whatsapp import enviar_mensaje_texto, enviar_botones

logger = logging.getLogger(__name__)

TELEFONO_DUENO = os.getenv("TELEFONO_DUENO", "")


def generar_codigo_referido(longitud: int = 8) -> str:
    """Genera un código único de referido alfanumérico"""
    return "".join(random.choices(string.ascii_uppercase + string.digits, k=longitud))


async def enviar_mensaje_marketing(
    db: AsyncSession,
    cliente: Cliente,
    tipo: TipoMarketing,
    mensaje: str,
    datos_extra: Optional[dict] = None,
) -> bool:
    """
    Envía un mensaje de marketing y registra el envío en la base de datos.

    Returns:
        True si el mensaje fue enviado exitosamente
    """
    try:
        # Verificar si ya se envió este tipo de marketing recientemente (últimas 24h)
        hace_un_dia = datetime.utcnow() - timedelta(hours=24)
        ya_enviado = await db.execute(
            select(Marketing).where(
                and_(
                    Marketing.cliente_id == cliente.id,
                    Marketing.tipo == tipo,
                    Marketing.fecha_envio >= hace_un_dia,
                )
            )
        )
        if ya_enviado.scalar_one_or_none():
            logger.info(f"Marketing {tipo} ya enviado a {cliente.telefono} en las últimas 24h")
            return False

        # Enviar mensaje
        enviado = await enviar_mensaje_texto(cliente.telefono, mensaje)

        # Registrar en base de datos
        registro = Marketing(
            tipo=tipo,
            cliente_id=cliente.id,
            resultado="enviado" if enviado else "error",
            mensaje=mensaje,
            datos_extra=datos_extra or {},
        )
        db.add(registro)
        await db.commit()

        return enviado
    except Exception as e:
        logger.error(f"Error al enviar mensaje de marketing a {cliente.telefono}: {e}")
        return False


async def campana_clientes_inactivos(db: AsyncSession) -> int:
    """
    Detecta clientes que no han visitado en 30+ días y les envía mensaje automático.

    Returns:
        Número de mensajes enviados
    """
    try:
        hace_30_dias = datetime.utcnow() - timedelta(days=30)

        # Clientes con última visita hace más de 30 días o nunca han visitado
        resultado = await db.execute(
            select(Cliente).where(
                and_(
                    Cliente.activo == True,
                    Cliente.ultima_visita <= hace_30_dias,
                )
            )
        )
        clientes_inactivos = resultado.scalars().all()

        enviados = 0
        for cliente in clientes_inactivos:
            # Mensajes según idioma
            mensajes = {
                "es": (
                    f"¡Hola {cliente.nombre}! 👋 Te extrañamos en {{}}\n\n"
                    f"Ha pasado un tiempo desde tu última visita. "
                    f"¿Cómo estás? Te tenemos una oferta especial del 10% de descuento "
                    f"en tu próxima cita.\n\n"
                    f"Escríbenos para agendar 😊"
                ),
                "en": (
                    f"Hi {cliente.nombre}! 👋 We miss you!\n\n"
                    f"It's been a while since your last visit. "
                    f"We have a special 10% discount waiting for you.\n\n"
                    f"Write us to schedule your appointment 😊"
                ),
                "pt": (
                    f"Olá {cliente.nombre}! 👋 Sentimos sua falta!\n\n"
                    f"Faz um tempo desde sua última visita. "
                    f"Temos um desconto especial de 10% para você.\n\n"
                    f"Escreva para agendar 😊"
                ),
            }

            # Obtener nombre del negocio
            config_res = await db.execute(select(Configuracion).limit(1))
            config = config_res.scalar_one_or_none()
            nombre_negocio = config.nombre_negocio if config else "nosotros"

            mensaje = mensajes.get(cliente.idioma, mensajes["es"]).format(nombre_negocio)

            if await enviar_mensaje_marketing(db, cliente, TipoMarketing.INACTIVO, mensaje):
                enviados += 1

            # Pequeña pausa para no saturar la API de Meta
            await asyncio.sleep(1)

        logger.info(f"Campaña de inactivos: {enviados} mensajes enviados de {len(clientes_inactivos)} clientes")
        return enviados
    except Exception as e:
        logger.error(f"Error en campaña de clientes inactivos: {e}")
        return 0


async def campana_cumpleanos(db: AsyncSession) -> int:
    """
    Detecta clientes con cumpleaños hoy y les envía felicitación con descuento.

    Returns:
        Número de mensajes de cumpleaños enviados
    """
    try:
        hoy = datetime.utcnow()

        # Buscar clientes con cumpleaños hoy (comparando mes y día)
        resultado = await db.execute(
            select(Cliente).where(
                and_(
                    Cliente.activo == True,
                    func.extract("month", Cliente.cumpleanos) == hoy.month,
                    func.extract("day", Cliente.cumpleanos) == hoy.day,
                )
            )
        )
        clientes_cumpleanos = resultado.scalars().all()

        # Obtener % de descuento configurado
        config_res = await db.execute(select(Configuracion).limit(1))
        config = config_res.scalar_one_or_none()
        descuento_cumpleanos = 15
        nombre_negocio = "nosotros"
        if config:
            nombre_negocio = config.nombre_negocio
            if config.descuentos_json:
                descuento_cumpleanos = config.descuentos_json.get("cumpleanos", 15)

        enviados = 0
        for cliente in clientes_cumpleanos:
            mensajes = {
                "es": (
                    f"🎂 ¡Feliz cumpleaños, {cliente.nombre}! 🎉\n\n"
                    f"En {nombre_negocio} te queremos mucho y queremos celebrar contigo.\n"
                    f"Como regalo de cumpleaños, tienes un *{descuento_cumpleanos}% de descuento* "
                    f"en cualquier servicio hoy.\n\n"
                    f"Solo escríbenos para agendar tu cita especial 🎁"
                ),
                "en": (
                    f"🎂 Happy Birthday, {cliente.nombre}! 🎉\n\n"
                    f"We at {nombre_negocio} want to celebrate with you!\n"
                    f"As a birthday gift, enjoy a *{descuento_cumpleanos}% discount* "
                    f"on any service today.\n\n"
                    f"Write us to schedule your special appointment 🎁"
                ),
                "pt": (
                    f"🎂 Feliz Aniversário, {cliente.nombre}! 🎉\n\n"
                    f"Em {nombre_negocio} queremos comemorar com você!\n"
                    f"Como presente de aniversário, você tem *{descuento_cumpleanos}% de desconto* "
                    f"em qualquer serviço hoje.\n\n"
                    f"Escreva para agendar sua consulta especial 🎁"
                ),
            }

            mensaje = mensajes.get(cliente.idioma, mensajes["es"])

            if await enviar_mensaje_marketing(db, cliente, TipoMarketing.CUMPLEANOS, mensaje,
                                              {"descuento": descuento_cumpleanos}):
                enviados += 1

            await asyncio.sleep(0.5)

        logger.info(f"Campaña de cumpleaños: {enviados} mensajes enviados")
        return enviados
    except Exception as e:
        logger.error(f"Error en campaña de cumpleaños: {e}")
        return 0


async def enviar_encuesta_satisfaccion(
    db: AsyncSession,
    cita: Cita,
    cliente: Cliente,
) -> bool:
    """
    Envía encuesta de satisfacción después de una cita completada.
    El cliente responde con un número del 1 al 5.

    Returns:
        True si la encuesta fue enviada
    """
    try:
        mensajes = {
            "es": (
                f"¡Gracias por tu visita, {cliente.nombre}! 😊\n\n"
                f"¿Cómo calificarías tu experiencia del {cita.fecha.strftime('%d/%m/%Y')}?\n\n"
                f"Responde con un número del 1 al 5:\n"
                f"1️⃣ Muy mala\n"
                f"2️⃣ Mala\n"
                f"3️⃣ Regular\n"
                f"4️⃣ Buena\n"
                f"5️⃣ Excelente\n\n"
                f"Tu opinión es muy importante para nosotros 🙏"
            ),
            "en": (
                f"Thank you for your visit, {cliente.nombre}! 😊\n\n"
                f"How would you rate your experience from {cita.fecha.strftime('%m/%d/%Y')}?\n\n"
                f"Reply with a number from 1 to 5:\n"
                f"1️⃣ Very bad\n2️⃣ Bad\n3️⃣ Fair\n4️⃣ Good\n5️⃣ Excellent\n\n"
                f"Your feedback is very important to us 🙏"
            ),
            "pt": (
                f"Obrigado pela sua visita, {cliente.nombre}! 😊\n\n"
                f"Como avaliaria sua experiência de {cita.fecha.strftime('%d/%m/%Y')}?\n\n"
                f"Responda com um número de 1 a 5:\n"
                f"1️⃣ Muito ruim\n2️⃣ Ruim\n3️⃣ Regular\n4️⃣ Bom\n5️⃣ Excelente\n\n"
                f"Sua opinião é muito importante para nós 🙏"
            ),
        }

        mensaje = mensajes.get(cliente.idioma, mensajes["es"])
        enviado = await enviar_mensaje_marketing(
            db, cliente, TipoMarketing.ENCUESTA, mensaje, {"cita_id": cita.id}
        )

        if enviado:
            cita.encuesta_enviada = True
            await db.commit()

        return enviado
    except Exception as e:
        logger.error(f"Error al enviar encuesta de satisfacción: {e}")
        return False


async def procesar_referido(
    db: AsyncSession,
    cliente_referidor: Cliente,
    telefono_referido: str,
) -> str:
    """
    Procesa un referido: da descuento a ambos clientes.

    Args:
        cliente_referidor: Cliente que refiere
        telefono_referido: Teléfono del nuevo cliente referido

    Returns:
        Mensaje de respuesta para el cliente
    """
    try:
        # Verificar que el referido no sea ya cliente
        resultado = await db.execute(
            select(Cliente).where(Cliente.telefono == telefono_referido)
        )
        cliente_existente = resultado.scalar_one_or_none()

        if cliente_existente:
            return "Ese número ya está registrado como cliente nuestro. El descuento de referido aplica solo para nuevos clientes."

        # Generar código de referido si el cliente no tiene uno
        if not cliente_referidor.codigo_referido:
            cliente_referidor.codigo_referido = generar_codigo_referido()
            await db.commit()

        # Obtener % de descuento por referido
        config_res = await db.execute(select(Configuracion).limit(1))
        config = config_res.scalar_one_or_none()
        descuento_referido = 10
        if config and config.descuentos_json:
            descuento_referido = config.descuentos_json.get("referido", 10)

        mensajes = {
            "es": (
                f"¡Perfecto! 🎉 Hemos registrado tu referido.\n\n"
                f"Tu código de referido es: *{cliente_referidor.codigo_referido}*\n\n"
                f"Cuando tu amigo agende su primera cita usando este código, "
                f"ambos recibirán un *{descuento_referido}% de descuento* en su próxima visita.\n\n"
                f"¡Gracias por recomendarnos! 🙏"
            ),
            "en": (
                f"Perfect! 🎉 Your referral has been registered.\n\n"
                f"Your referral code is: *{cliente_referidor.codigo_referido}*\n\n"
                f"When your friend books their first appointment using this code, "
                f"both of you will receive a *{descuento_referido}% discount*.\n\n"
                f"Thank you for recommending us! 🙏"
            ),
        }

        return mensajes.get(cliente_referidor.idioma, mensajes["es"])
    except Exception as e:
        logger.error(f"Error al procesar referido: {e}")
        return "Hubo un error al procesar el referido. Por favor intenta de nuevo."


async def enviar_recordatorio_cita(
    db: AsyncSession,
    cita: Cita,
    cliente: Cliente,
) -> bool:
    """
    Envía recordatorio de cita 24 horas antes.

    Returns:
        True si el recordatorio fue enviado
    """
    try:
        hora_str = cita.hora
        fecha_str = cita.fecha.strftime("%d/%m/%Y")

        servicio_nombre = ""
        if cita.servicio:
            servicio_nombre = f"para {cita.servicio.nombre} "

        empleado_nombre = ""
        if cita.empleado:
            empleado_nombre = f"con {cita.empleado.nombre} "

        mensajes = {
            "es": (
                f"⏰ *Recordatorio de Cita*\n\n"
                f"Hola {cliente.nombre}, te recordamos que mañana tienes una cita:\n\n"
                f"📅 Fecha: {fecha_str}\n"
                f"🕐 Hora: {hora_str}\n"
                f"{f'💼 Servicio: {cita.servicio.nombre}' if cita.servicio else ''}\n"
                f"{f'👤 Con: {cita.empleado.nombre}' if cita.empleado else ''}\n\n"
                f"Si necesitas cancelar o reprogramar, escríbenos con anticipación.\n"
                f"¡Te esperamos! 😊"
            ),
            "en": (
                f"⏰ *Appointment Reminder*\n\n"
                f"Hello {cliente.nombre}, your appointment is tomorrow:\n\n"
                f"📅 Date: {cita.fecha.strftime('%m/%d/%Y')}\n"
                f"🕐 Time: {hora_str}\n"
                f"{f'💼 Service: {cita.servicio.nombre}' if cita.servicio else ''}\n"
                f"{f'👤 With: {cita.empleado.nombre}' if cita.empleado else ''}\n\n"
                f"Need to reschedule? Write us anytime. See you! 😊"
            ),
            "pt": (
                f"⏰ *Lembrete de Consulta*\n\n"
                f"Olá {cliente.nombre}, lembrete da sua consulta amanhã:\n\n"
                f"📅 Data: {fecha_str}\n"
                f"🕐 Horário: {hora_str}\n"
                f"{f'💼 Serviço: {cita.servicio.nombre}' if cita.servicio else ''}\n"
                f"{f'👤 Com: {cita.empleado.nombre}' if cita.empleado else ''}\n\n"
                f"Precisa remarcar? Escreva-nos. Até amanhã! 😊"
            ),
        }

        mensaje = mensajes.get(cliente.idioma, mensajes["es"])
        enviado = await enviar_mensaje_texto(cliente.telefono, mensaje)

        if enviado:
            cita.recordatorio_enviado = True
            await db.commit()
            logger.info(f"Recordatorio enviado para cita {cita.id} al cliente {cliente.telefono}")

        return enviado
    except Exception as e:
        logger.error(f"Error al enviar recordatorio de cita {cita.id}: {e}")
        return False


async def notificar_empleado_nueva_cita(
    empleado_telefono: str,
    cliente_nombre: str,
    fecha: datetime,
    hora: str,
    servicio_nombre: Optional[str] = None,
) -> bool:
    """Notifica al empleado cuando le asignan una nueva cita"""
    try:
        servicio_texto = f"\n💼 Servicio: {servicio_nombre}" if servicio_nombre else ""
        mensaje = (
            f"📅 *Nueva Cita Asignada*\n\n"
            f"👤 Cliente: {cliente_nombre}\n"
            f"📅 Fecha: {fecha.strftime('%d/%m/%Y')}\n"
            f"🕐 Hora: {hora}"
            f"{servicio_texto}\n\n"
            f"¡Te esperamos puntual! ✅"
        )
        return await enviar_mensaje_texto(empleado_telefono, mensaje)
    except Exception as e:
        logger.error(f"Error al notificar al empleado: {e}")
        return False


async def notificar_dueno_nueva_cita(
    cliente_nombre: str,
    fecha: datetime,
    hora: str,
    servicio_nombre: Optional[str] = None,
) -> bool:
    """Notifica al dueño cuando llega una nueva cita"""
    if not TELEFONO_DUENO:
        return False
    try:
        servicio_texto = f"\n💼 Servicio: {servicio_nombre}" if servicio_nombre else ""
        mensaje = (
            f"🔔 *Nueva Cita Agendada*\n\n"
            f"👤 Cliente: {cliente_nombre}\n"
            f"📅 Fecha: {fecha.strftime('%d/%m/%Y')}\n"
            f"🕐 Hora: {hora}"
            f"{servicio_texto}"
        )
        return await enviar_mensaje_texto(TELEFONO_DUENO, mensaje)
    except Exception as e:
        logger.error(f"Error al notificar al dueño: {e}")
        return False


async def tarea_marketing_automatico():
    """
    Tarea de background que corre en bucle cada 5 minutos:
    1. Recordatorios de citas 24h antes
    2. Cumpleaños (9am UTC)
    3. Inactivos (10am UTC)
    4. Encuestas post-cita
    5. Reporte de voz semanal (lunes 8am UTC)
    6. Alertas de stock bajo (viernes 6pm UTC)
    7. Promociones programadas (cada hora)
    """
    logger.info("Iniciando tarea de marketing automático en background")

    while True:
        try:
            ahora = datetime.utcnow()
            hora_actual = ahora.hour
            minuto_actual = ahora.minute
            dia_semana = ahora.weekday()  # 0=lunes, 6=domingo

            async with AsyncSessionLocal() as db:
                # ---- Recordatorios de citas (cada 5 minutos) ----
                await _procesar_recordatorios(db, ahora)

                # ---- Encuestas post-cita (cada 5 minutos) ----
                await _procesar_encuestas_pendientes(db, ahora)

                # ---- Solo una vez por franja horaria (minuto 0-4) ----
                if minuto_actual < 5:

                    # Cumpleaños: 9am UTC
                    if hora_actual == 9:
                        await campana_cumpleanos(db)

                    # Inactivos: 10am UTC
                    elif hora_actual == 10:
                        await campana_clientes_inactivos(db)

                    # Reporte de voz semanal: lunes 8am UTC
                    elif hora_actual == 8 and dia_semana == 0:
                        await _enviar_reporte_semanal_lunes(db)

                    # Alerta stock bajo: viernes 6pm UTC
                    elif hora_actual == 18 and dia_semana == 4:
                        from app.services.inventory import alertar_stock_bajo
                        await alertar_stock_bajo(db)

                    # Promociones programadas: cada hora
                    await _procesar_promociones_programadas(db, ahora)

            await asyncio.sleep(300)  # cada 5 minutos

        except Exception as e:
            logger.error(f"Error en tarea de marketing automático: {e}")
            await asyncio.sleep(60)


async def _procesar_recordatorios(db: AsyncSession, ahora: datetime):
    """Procesa y envía recordatorios de citas próximas en 24h"""
    try:
        manana_inicio = ahora + timedelta(hours=23)
        manana_fin = ahora + timedelta(hours=25)

        resultado = await db.execute(
            select(Cita).where(
                and_(
                    Cita.fecha >= manana_inicio,
                    Cita.fecha <= manana_fin,
                    Cita.estado == EstadoCita.CONFIRMADA,
                    Cita.recordatorio_enviado == False,
                )
            )
        )
        citas = resultado.scalars().all()

        for cita in citas:
            cliente_res = await db.execute(select(Cliente).where(Cliente.id == cita.cliente_id))
            cliente = cliente_res.scalar_one_or_none()
            if cliente:
                await enviar_recordatorio_cita(db, cita, cliente)
                await asyncio.sleep(0.5)

        if citas:
            logger.info(f"Recordatorios procesados: {len(citas)} citas")
    except Exception as e:
        logger.error(f"Error al procesar recordatorios: {e}")


async def _procesar_encuestas_pendientes(db: AsyncSession, ahora: datetime):
    """Envía encuestas de satisfacción para citas completadas hace 1-2 horas"""
    try:
        hace_1h = ahora - timedelta(hours=1)
        hace_2h = ahora - timedelta(hours=2)

        resultado = await db.execute(
            select(Cita).where(
                and_(
                    Cita.fecha >= hace_2h,
                    Cita.fecha <= hace_1h,
                    Cita.estado == EstadoCita.COMPLETADA,
                    Cita.encuesta_enviada == False,
                )
            )
        )
        citas = resultado.scalars().all()

        for cita in citas:
            cliente_res = await db.execute(select(Cliente).where(Cliente.id == cita.cliente_id))
            cliente = cliente_res.scalar_one_or_none()
            if cliente:
                await enviar_encuesta_satisfaccion(db, cita, cliente)
                await asyncio.sleep(0.5)
    except Exception as e:
        logger.error(f"Error al procesar encuestas pendientes: {e}")


async def _enviar_reporte_semanal_lunes(db: AsyncSession):
    """
    Genera y envía el reporte semanal de voz al dueño cada lunes a las 8am.
    Usa Claude para redactar el texto y ElevenLabs para generar el audio.
    Si ElevenLabs falla, envía el reporte como texto.
    """
    dueno_tel = os.getenv("TELEFONO_DUENO", "")
    if not dueno_tel:
        logger.warning("No hay teléfono del dueño para enviar reporte semanal")
        return

    try:
        from app.utils.reports import generar_estadisticas_periodo
        from app.services.claude_ai import generar_reporte_voz
        from app.services.elevenlabs import generar_audio_reporte
        from datetime import timedelta

        ahora = datetime.utcnow()
        inicio = ahora - timedelta(days=7)
        stats = await generar_estadisticas_periodo(db, inicio, ahora)

        # Obtener nombre del negocio
        config_res = await db.execute(select(Configuracion).limit(1))
        config = config_res.scalar_one_or_none()
        nombre_negocio = config.nombre_negocio if config else "Mi Negocio"

        periodo = f"semana del {inicio.strftime('%d/%m')} al {ahora.strftime('%d/%m/%Y')}"

        # Generar texto del reporte con Claude
        texto = await generar_reporte_voz(stats, nombre_negocio, periodo)

        # Intentar enviar como audio
        audio = await generar_audio_reporte(texto)
        if audio:
            enviado = await enviar_mensaje_texto(dueno_tel, "📊 *Reporte semanal de voz* — escucha el resumen de la semana:")
            from app.services.whatsapp import enviar_audio
            await enviar_audio(dueno_tel, audio, "reporte_semanal.mp3")
            logger.info("Reporte semanal de voz enviado al dueño")
        else:
            # Fallback: enviar como texto
            await enviar_mensaje_texto(dueno_tel, f"📊 *Reporte Semanal — {nombre_negocio}*\n\n{texto}")
            logger.info("Reporte semanal enviado como texto (ElevenLabs no disponible)")

    except Exception as e:
        logger.error(f"Error al enviar reporte semanal del lunes: {e}")


async def _procesar_promociones_programadas(db: AsyncSession, ahora: datetime):
    """
    Revisa si hay promociones programadas para enviar en este momento.
    Una promoción se envía cuando su fecha_envio <= ahora y no ha sido enviada.
    """
    try:
        from app.models.database import Promocion
        resultado = await db.execute(
            select(Promocion).where(
                and_(
                    Promocion.activa == True,
                    Promocion.fecha_envio <= ahora,
                    Promocion.enviada == False,
                )
            )
        )
        promociones = resultado.scalars().all()

        for promo in promociones:
            enviados = 0
            # Obtener destinatarios
            if promo.clientes_ids:
                query = select(Cliente).where(Cliente.id.in_(promo.clientes_ids), Cliente.activo == True)
            else:
                query = select(Cliente).where(Cliente.activo == True)

            clientes_res = await db.execute(query)
            clientes = clientes_res.scalars().all()

            for cliente in clientes:
                if await enviar_mensaje_texto(cliente.telefono, promo.mensaje):
                    enviados += 1
                    await asyncio.sleep(0.5)  # Pausa para no saturar la API de Meta

            promo.enviada = True
            promo.total_enviados = enviados
            await db.commit()
            logger.info(f"Promoción '{promo.nombre}' enviada a {enviados} clientes")

    except Exception as e:
        # Si la tabla no existe aún, ignorar silenciosamente
        logger.debug(f"Error al procesar promociones programadas: {e}")
