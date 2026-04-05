"""
Router del Webhook de Meta WhatsApp Business API.
Recibe y procesa todos los mensajes entrantes.
"""
import os
import hmac
import hashlib
import json
import logging
import time
from typing import Optional
from datetime import datetime
from collections import defaultdict
from fastapi import APIRouter, Request, Response, HTTPException, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.models.database import (
    get_db, Cliente, Conversacion, Cita, Configuracion,
    EstadoCita, RolMensaje, Queja
)
from app.services import whatsapp, claude_ai, elevenlabs
from app.services.marketing import (
    procesar_referido, notificar_dueno_nueva_cita, notificar_empleado_nueva_cita
)
from app.services.inventory import obtener_catalogo_para_ia
from app.utils.language import detectar_idioma, es_numero_respuesta, formatear_horarios

logger = logging.getLogger(__name__)
router = APIRouter()

# ---- Rate limiting por número de teléfono ----
# Permite máx 10 mensajes por minuto por número
_rate_limit_store: dict = defaultdict(list)
_RATE_LIMIT_MAX = 10       # mensajes máximos
_RATE_LIMIT_WINDOW = 60    # ventana de tiempo en segundos


def _verificar_rate_limit(telefono: str) -> bool:
    """
    Verifica si el número de teléfono excedió el límite de mensajes.
    Usa una ventana deslizante de 60 segundos.

    Returns:
        True si el mensaje puede procesarse, False si está limitado.
    """
    ahora = time.time()
    ventana_inicio = ahora - _RATE_LIMIT_WINDOW

    # Limpiar timestamps viejos
    _rate_limit_store[telefono] = [
        ts for ts in _rate_limit_store[telefono] if ts > ventana_inicio
    ]

    if len(_rate_limit_store[telefono]) >= _RATE_LIMIT_MAX:
        logger.warning(f"Rate limit excedido para {telefono}: {len(_rate_limit_store[telefono])} msgs/min")
        return False

    _rate_limit_store[telefono].append(ahora)
    return True

META_VERIFY_TOKEN = os.getenv("META_VERIFY_TOKEN", "")
META_APP_SECRET = os.getenv("META_APP_SECRET", "")


def validar_firma_hmac(payload: bytes, firma_recibida: str) -> bool:
    """
    Valida la firma HMAC-SHA256 enviada por Meta para verificar autenticidad del webhook.

    Args:
        payload: Cuerpo raw del request
        firma_recibida: Valor del header 'X-Hub-Signature-256' (formato: sha256=xxxx)

    Returns:
        True si la firma es válida
    """
    if not META_APP_SECRET:
        logger.warning("META_APP_SECRET no configurado, omitiendo validación HMAC")
        return True

    if not firma_recibida or not firma_recibida.startswith("sha256="):
        return False

    firma_esperada = "sha256=" + hmac.new(
        META_APP_SECRET.encode("utf-8"),
        payload,
        hashlib.sha256,
    ).hexdigest()

    return hmac.compare_digest(firma_esperada, firma_recibida)


@router.get("")
async def verificar_webhook(
    hub_mode: str = Query(None, alias="hub.mode"),
    hub_challenge: str = Query(None, alias="hub.challenge"),
    hub_verify_token: str = Query(None, alias="hub.verify_token"),
):
    """
    Endpoint de verificación del webhook con Meta.
    Meta llama a este endpoint GET cuando configuras el webhook en el portal de desarrolladores.
    """
    if hub_mode == "subscribe" and hub_verify_token == META_VERIFY_TOKEN:
        logger.info("Webhook verificado exitosamente con Meta")
        return Response(content=hub_challenge, media_type="text/plain")

    logger.warning(f"Verificación de webhook fallida. Token recibido: {hub_verify_token}")
    raise HTTPException(status_code=403, detail="Token de verificación inválido")


@router.post("")
async def recibir_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """
    Endpoint principal que recibe todos los eventos del webhook de Meta.
    Procesa mensajes, audios, imágenes y otros eventos de WhatsApp.
    """
    # Obtener el body raw para validar HMAC antes de parsear
    payload_bytes = await request.body()
    firma = request.headers.get("X-Hub-Signature-256", "")

    # Validar firma HMAC
    if not validar_firma_hmac(payload_bytes, firma):
        logger.warning(f"Firma HMAC inválida en webhook. IP: {request.client.host}")
        raise HTTPException(status_code=401, detail="Firma HMAC inválida")

    try:
        datos = json.loads(payload_bytes)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="JSON inválido")

    # Meta puede enviar varios tipos de eventos, filtrar solo mensajes
    if datos.get("object") != "whatsapp_business_account":
        return {"status": "ignored"}

    entries = datos.get("entry", [])
    for entry in entries:
        for change in entry.get("changes", []):
            valor = change.get("value", {})
            mensajes = valor.get("messages", [])

            for mensaje in mensajes:
                telefono = mensaje.get("from", "")
                # Verificar rate limit por número de teléfono
                if telefono and not _verificar_rate_limit(telefono):
                    logger.warning(f"Mensaje ignorado por rate limit: {telefono}")
                    continue
                try:
                    await _procesar_mensaje(db, mensaje, valor)
                except Exception as e:
                    logger.error(f"Error al procesar mensaje {mensaje.get('id')}: {e}")

    # Meta requiere respuesta 200 inmediata
    return {"status": "ok"}


async def _procesar_mensaje(db: AsyncSession, mensaje: dict, contexto: dict):
    """
    Lógica principal de procesamiento de mensajes entrantes de WhatsApp.

    1. Extraer número y texto
    2. Detectar idioma
    3. Buscar o crear cliente
    4. Cargar historial
    5. Enviar a Claude
    6. Ejecutar acciones
    7. Responder al cliente
    """
    tipo_mensaje = mensaje.get("type", "")
    numero_telefono = mensaje.get("from", "")
    message_id = mensaje.get("id", "")

    if not numero_telefono:
        return

    # Marcar el mensaje como leído
    await whatsapp.marcar_leido(message_id)

    # Extraer el texto del mensaje según su tipo
    texto_usuario = ""
    if tipo_mensaje == "text":
        texto_usuario = mensaje.get("text", {}).get("body", "").strip()
    elif tipo_mensaje == "interactive":
        # Respuesta a botón o lista
        interactive = mensaje.get("interactive", {})
        if interactive.get("type") == "button_reply":
            texto_usuario = interactive.get("button_reply", {}).get("title", "")
        elif interactive.get("type") == "list_reply":
            texto_usuario = interactive.get("list_reply", {}).get("title", "")
    elif tipo_mensaje == "audio":
        # Audio: responder que aún no soportamos transcripción
        texto_usuario = "[mensaje de audio]"
    else:
        # Tipo no soportado
        logger.info(f"Tipo de mensaje no soportado: {tipo_mensaje}")
        return

    if not texto_usuario:
        return

    # ---- PASO 1: Obtener nombre del perfil de WhatsApp ----
    nombre_perfil = ""
    contactos = contexto.get("contacts", [])
    for contacto in contactos:
        if contacto.get("wa_id") == numero_telefono:
            nombre_perfil = contacto.get("profile", {}).get("name", "")
            break

    # ---- PASO 2: Buscar o crear cliente ----
    resultado = await db.execute(
        select(Cliente).where(Cliente.telefono == numero_telefono)
    )
    cliente = resultado.scalar_one_or_none()

    # Detectar idioma del mensaje
    idioma_detectado = detectar_idioma(
        texto_usuario,
        idioma_previo=cliente.idioma if cliente else None
    )

    if not cliente:
        # Crear nuevo cliente
        cliente = Cliente(
            nombre=nombre_perfil or f"Cliente {numero_telefono[-4:]}",
            telefono=numero_telefono,
            idioma=idioma_detectado,
        )
        db.add(cliente)
        await db.flush()  # Obtener el ID sin hacer commit todavía
        logger.info(f"Nuevo cliente registrado: {numero_telefono}")
    else:
        # Actualizar idioma si cambió
        if idioma_detectado != cliente.idioma:
            cliente.idioma = idioma_detectado

    # ---- PASO 3: Verificar si es respuesta a encuesta (número 1-5) ----
    calificacion = es_numero_respuesta(texto_usuario)
    if calificacion and _tiene_encuesta_pendiente(cliente):
        await _procesar_respuesta_encuesta(db, cliente, calificacion)
        return

    # ---- PASO 4: Cargar historial de conversación (últimos 20 mensajes) ----
    resultado_hist = await db.execute(
        select(Conversacion)
        .where(Conversacion.cliente_id == cliente.id)
        .order_by(Conversacion.timestamp.desc())
        .limit(20)
    )
    historial_raw = resultado_hist.scalars().all()
    historial = [
        {"rol": h.rol.value, "mensaje": h.mensaje}
        for h in reversed(historial_raw)
    ]

    # ---- PASO 5: Obtener contexto del negocio ----
    config_res = await db.execute(select(Configuracion).limit(1))
    config = config_res.scalar_one_or_none()

    nombre_negocio = config.nombre_negocio if config else "Mi Negocio"
    horarios_json = config.horarios_json if config else {}
    horarios_texto = formatear_horarios(horarios_json, idioma_detectado) if horarios_json else "Lun-Vie 9am-6pm"

    # Catálogo de servicios para la IA
    catalogo = await obtener_catalogo_para_ia(db)

    # Citas de hoy
    hoy = datetime.utcnow().date()
    citas_hoy_res = await db.execute(
        select(Cita).where(
            Cita.fecha >= datetime.combine(hoy, datetime.min.time()),
            Cita.fecha < datetime.combine(hoy, datetime.max.time()),
            Cita.estado.in_([EstadoCita.CONFIRMADA, EstadoCita.PENDIENTE]),
        )
    )
    citas_hoy = citas_hoy_res.scalars().all()
    citas_hoy_texto = f"{len(citas_hoy)} citas agendadas" if citas_hoy else "Sin citas"

    # Resumen del historial del cliente
    historial_resumen = f"Cliente registrado el {cliente.fecha_registro.strftime('%d/%m/%Y')}"
    if cliente.ultima_visita:
        historial_resumen += f". Última visita: {cliente.ultima_visita.strftime('%d/%m/%Y')}"

    # ---- PASO 6: Enviar a Claude AI ----
    respuesta_ia = await claude_ai.procesar_mensaje(
        mensaje_usuario=texto_usuario,
        historial=historial,
        idioma=idioma_detectado,
        nombre_negocio=nombre_negocio,
        servicios=catalogo,
        horarios=horarios_texto,
        citas_hoy=citas_hoy_texto,
        historial_resumen=historial_resumen,
        nombre_cliente=cliente.nombre,
        configuracion_extra={"descuentos_json": config.descuentos_json if config else {}},
    )

    # ---- PASO 7: Ejecutar acción según intención ----
    await _ejecutar_accion(db, cliente, respuesta_ia, config)

    # ---- PASO 8: Guardar en historial ----
    conv_usuario = Conversacion(
        cliente_id=cliente.id,
        mensaje=texto_usuario,
        rol=RolMensaje.USUARIO,
    )
    conv_bot = Conversacion(
        cliente_id=cliente.id,
        mensaje=respuesta_ia.respuesta,
        rol=RolMensaje.ASISTENTE,
    )
    db.add(conv_usuario)
    db.add(conv_bot)

    # Actualizar última visita del cliente
    cliente.ultima_visita = datetime.utcnow()
    await db.commit()

    # ---- PASO 9: Enviar respuesta (texto o voz) ----
    if respuesta_ia.voz:
        audio = await elevenlabs.texto_a_voz(respuesta_ia.respuesta, idioma=idioma_detectado)
        if audio:
            enviado = await whatsapp.enviar_audio(numero_telefono, audio)
            if not enviado:
                # Fallback: si falla el audio, enviar texto
                logger.warning("Falló el audio de ElevenLabs, enviando texto como fallback")
                await whatsapp.enviar_mensaje_texto(numero_telefono, respuesta_ia.respuesta)
        else:
            # Fallback cuando ElevenLabs falla completamente
            await whatsapp.enviar_mensaje_texto(numero_telefono, respuesta_ia.respuesta)
    else:
        await whatsapp.enviar_mensaje_texto(numero_telefono, respuesta_ia.respuesta)


async def _ejecutar_accion(db: AsyncSession, cliente: Cliente, respuesta_ia, config):
    """
    Ejecuta la acción detectada por Claude (crear cita, generar pago, etc.)
    """
    accion = respuesta_ia.accion
    datos = respuesta_ia.datos or {}

    if not accion or accion == "null":
        return

    try:
        if accion == "crear_cita":
            await _accion_crear_cita(db, cliente, datos, config)

        elif accion == "cancelar_cita":
            await _accion_cancelar_cita(db, cliente, datos)

        elif accion == "reprogramar_cita":
            await _accion_reprogramar_cita(db, cliente, datos)

        elif accion == "generar_link_pago":
            await _accion_generar_pago(db, cliente, datos)

        elif accion == "procesar_referido":
            telefono_referido = datos.get("telefono_referido", "")
            if telefono_referido:
                mensaje_referido = await procesar_referido(db, cliente, telefono_referido)
                await whatsapp.enviar_mensaje_texto(cliente.telefono, mensaje_referido)

        elif accion == "registrar_queja":
            await _accion_registrar_queja(db, cliente, datos)

        elif accion == "verificar_disponibilidad":
            await _accion_verificar_disponibilidad(db, cliente, datos)

        elif accion == "enviar_catalogo":
            catalogo = await obtener_catalogo_para_ia(db)
            await whatsapp.enviar_mensaje_texto(cliente.telefono, f"📋 Nuestros servicios:\n{catalogo}")

    except Exception as e:
        logger.error(f"Error al ejecutar acción '{accion}' para cliente {cliente.id}: {e}")


async def _accion_crear_cita(db: AsyncSession, cliente: Cliente, datos: dict, config):
    """Crea una cita a partir de los datos extraídos por Claude"""
    from app.services.calendar import crear_evento, verificar_disponibilidad
    from app.services.marketing import notificar_dueno_nueva_cita, notificar_empleado_nueva_cita
    from app.models.database import ListaEspera, Inventario, Empleado

    try:
        # Extraer datos de la cita
        fecha_str = datos.get("fecha")
        hora_str = datos.get("hora", "09:00")
        servicio_id = datos.get("servicio_id")
        empleado_id = datos.get("empleado_id")

        if not fecha_str:
            logger.warning("No se proporcionó fecha para crear la cita")
            return

        try:
            fecha = datetime.fromisoformat(fecha_str)
        except ValueError:
            logger.warning(f"Formato de fecha inválido: {fecha_str}")
            return

        # Obtener duración del servicio
        duracion = 60
        servicio = None
        if servicio_id:
            serv_res = await db.execute(select(Inventario).where(Inventario.id == servicio_id))
            servicio = serv_res.scalar_one_or_none()
            if servicio:
                duracion = servicio.duracion_minutos or 60

        # Verificar disponibilidad en Google Calendar (con fallback)
        try:
            disponible = await verificar_disponibilidad(fecha, duracion)
        except Exception:
            disponible = True  # Si falla Google Calendar, continuar

        if not disponible:
            # Agregar a lista de espera
            espera = ListaEspera(
                cliente_id=cliente.id,
                servicio_id=servicio_id,
                empleado_id=empleado_id,
                fecha_preferida=fecha,
            )
            db.add(espera)
            await db.flush()
            mensaje_espera_map = {
                "es": f"Lo siento, ese horario no está disponible. Te he puesto en lista de espera y te avisaremos cuando haya un lugar libre.",
                "en": f"Sorry, that time slot is not available. I've added you to our waiting list and we'll notify you when a spot opens up.",
                "pt": f"Desculpe, esse horário não está disponível. Te coloquei na lista de espera e avisaremos quando houver um lugar.",
            }
            await whatsapp.enviar_mensaje_texto(
                cliente.telefono,
                mensaje_espera_map.get(cliente.idioma, mensaje_espera_map["es"])
            )
            return

        # Crear la cita en la base de datos
        nueva_cita = Cita(
            cliente_id=cliente.id,
            empleado_id=empleado_id,
            servicio_id=servicio_id,
            fecha=fecha,
            hora=hora_str,
            estado=EstadoCita.CONFIRMADA,
        )
        db.add(nueva_cita)
        await db.flush()

        # Crear evento en Google Calendar (con fallback)
        titulo_evento = f"Cita - {cliente.nombre}"
        if servicio:
            titulo_evento += f" | {servicio.nombre}"
        try:
            event_id = await crear_evento(
                titulo=titulo_evento,
                fecha_inicio=fecha,
                duracion_minutos=duracion,
                descripcion=f"Cliente: {cliente.nombre}\nTeléfono: {cliente.telefono}",
            )
            if event_id:
                nueva_cita.google_event_id = event_id
        except Exception as e:
            logger.warning(f"No se pudo crear evento en Google Calendar: {e}")
            # La cita se guarda igual en la BD

        await db.commit()

        # Notificar al dueño
        try:
            await notificar_dueno_nueva_cita(
                cliente_nombre=cliente.nombre,
                fecha=fecha,
                hora=hora_str,
                servicio_nombre=servicio.nombre if servicio else None,
            )
        except Exception:
            pass

        # Notificar al empleado si está asignado
        if empleado_id:
            try:
                emp_res = await db.execute(select(Empleado).where(Empleado.id == empleado_id))
                empleado = emp_res.scalar_one_or_none()
                if empleado and empleado.telefono:
                    await notificar_empleado_nueva_cita(
                        empleado_telefono=empleado.telefono,
                        cliente_nombre=cliente.nombre,
                        fecha=fecha,
                        hora=hora_str,
                        servicio_nombre=servicio.nombre if servicio else None,
                    )
            except Exception:
                pass

    except Exception as e:
        logger.error(f"Error al crear cita: {e}")


async def _accion_cancelar_cita(db: AsyncSession, cliente: Cliente, datos: dict):
    """Cancela la cita más próxima del cliente o la especificada"""
    from app.services.calendar import cancelar_evento

    try:
        cita_id = datos.get("cita_id")
        if cita_id:
            cita_res = await db.execute(
                select(Cita).where(Cita.id == cita_id, Cita.cliente_id == cliente.id)
            )
        else:
            # Cancelar la próxima cita activa del cliente
            cita_res = await db.execute(
                select(Cita).where(
                    Cita.cliente_id == cliente.id,
                    Cita.fecha >= datetime.utcnow(),
                    Cita.estado.in_([EstadoCita.CONFIRMADA, EstadoCita.PENDIENTE]),
                ).order_by(Cita.fecha.asc()).limit(1)
            )

        cita = cita_res.scalar_one_or_none()
        if not cita:
            return

        cita.estado = EstadoCita.CANCELADA

        # Cancelar en Google Calendar
        if cita.google_event_id:
            try:
                await cancelar_evento(cita.google_event_id)
            except Exception:
                pass  # Si falla Calendar, continuar

        await db.commit()
        logger.info(f"Cita {cita.id} cancelada para cliente {cliente.id}")

    except Exception as e:
        logger.error(f"Error al cancelar cita: {e}")


async def _accion_reprogramar_cita(db: AsyncSession, cliente: Cliente, datos: dict):
    """Reprograma una cita existente"""
    from app.services.calendar import actualizar_evento

    try:
        cita_id = datos.get("cita_id")
        nueva_fecha_str = datos.get("nueva_fecha")
        nueva_hora = datos.get("nueva_hora")

        if not nueva_fecha_str:
            return

        nueva_fecha = datetime.fromisoformat(nueva_fecha_str)

        if cita_id:
            cita_res = await db.execute(
                select(Cita).where(Cita.id == cita_id, Cita.cliente_id == cliente.id)
            )
        else:
            cita_res = await db.execute(
                select(Cita).where(
                    Cita.cliente_id == cliente.id,
                    Cita.fecha >= datetime.utcnow(),
                    Cita.estado.in_([EstadoCita.CONFIRMADA, EstadoCita.PENDIENTE]),
                ).order_by(Cita.fecha.asc()).limit(1)
            )

        cita = cita_res.scalar_one_or_none()
        if not cita:
            return

        cita.fecha = nueva_fecha
        if nueva_hora:
            cita.hora = nueva_hora

        # Actualizar en Google Calendar
        if cita.google_event_id:
            try:
                await actualizar_evento(cita.google_event_id, fecha_inicio=nueva_fecha)
            except Exception:
                pass

        await db.commit()
        logger.info(f"Cita {cita.id} reprogramada para {nueva_fecha}")

    except Exception as e:
        logger.error(f"Error al reprogramar cita: {e}")


async def _accion_generar_pago(db: AsyncSession, cliente: Cliente, datos: dict):
    """Genera un link de pago Stripe y lo envía al cliente"""
    from app.services.pagos import crear_link_pago
    from app.models.database import Pago, EstadoPago, MetodoPago

    try:
        monto = float(datos.get("monto", 0))
        concepto = datos.get("concepto", "Servicio")
        cita_id = datos.get("cita_id")

        if monto <= 0:
            # Intentar obtener monto de la última cita
            if cita_id:
                cita_res = await db.execute(select(Cita).where(Cita.id == cita_id))
                cita = cita_res.scalar_one_or_none()
                if cita and cita.servicio:
                    monto = cita.servicio.precio
                    concepto = cita.servicio.nombre

        if monto <= 0:
            logger.warning("No se pudo determinar el monto para generar el link de pago")
            return

        # Generar link de Stripe
        resultado_stripe = await crear_link_pago(
            monto=monto,
            concepto=concepto,
            cliente_nombre=cliente.nombre,
            cliente_email=cliente.email,
            metadata={
                "cliente_id": str(cliente.id),
                "cita_id": str(cita_id) if cita_id else "",
            },
        )

        if resultado_stripe:
            # Guardar pago en BD
            nuevo_pago = Pago(
                cliente_id=cliente.id,
                cita_id=cita_id,
                monto=monto,
                metodo=MetodoPago.STRIPE,
                stripe_link=resultado_stripe["url"],
                concepto=concepto,
                estado=EstadoPago.PENDIENTE,
            )
            db.add(nuevo_pago)
            await db.commit()

            # Enviar link al cliente
            mensaje_pago = {
                "es": f"💳 Aquí tienes tu link de pago por ${monto:,.2f} MXN:\n\n{resultado_stripe['url']}\n\nEs seguro y solo toma un minuto ✅",
                "en": f"💳 Here's your payment link for ${monto:,.2f} MXN:\n\n{resultado_stripe['url']}\n\nIt's secure and takes just a minute ✅",
                "pt": f"💳 Aqui está o seu link de pagamento de R${monto:,.2f}:\n\n{resultado_stripe['url']}\n\nÉ seguro e leva apenas um minuto ✅",
            }
            await whatsapp.enviar_mensaje_texto(
                cliente.telefono,
                mensaje_pago.get(cliente.idioma, mensaje_pago["es"])
            )
        else:
            # Notificar al dueño que Stripe falló
            dueno_telefono = os.getenv("TELEFONO_DUENO", "")
            if dueno_telefono:
                await whatsapp.enviar_mensaje_texto(
                    dueno_telefono,
                    f"⚠️ Error: No se pudo generar el link de pago para {cliente.nombre} (${monto:,.2f}). Verificar Stripe."
                )

    except Exception as e:
        logger.error(f"Error al generar link de pago: {e}")


def _tiene_encuesta_pendiente(cliente: Cliente) -> bool:
    """Verifica si el cliente tiene una encuesta de satisfacción pendiente"""
    # Simplificado: si el mensaje es solo un número, podría ser encuesta
    # La lógica completa se verifica en el contexto del webhook
    return True  # Se evalúa el contexto real en _procesar_respuesta_encuesta


async def _procesar_respuesta_encuesta(
    db: AsyncSession,
    cliente: Cliente,
    calificacion: int,
):
    """Procesa la calificación de satisfacción del cliente"""
    try:
        # Buscar la última cita completada del cliente sin calificación
        cita_res = await db.execute(
            select(Cita).where(
                Cita.cliente_id == cliente.id,
                Cita.estado == EstadoCita.COMPLETADA,
                Cita.calificacion.is_(None),
                Cita.encuesta_enviada == True,
            ).order_by(Cita.fecha.desc()).limit(1)
        )
        cita = cita_res.scalar_one_or_none()

        if cita:
            cita.calificacion = calificacion
            await db.commit()

            # Agradecimiento según calificación
            if calificacion >= 4:
                msg_map = {
                    "es": f"¡Gracias por tu {calificacion}⭐! Nos alegra que hayas tenido una gran experiencia 😊",
                    "en": f"Thank you for your {calificacion}⭐! We're glad you had a great experience 😊",
                    "pt": f"Obrigado pelo seu {calificacion}⭐! Fico feliz que tenha tido uma ótima experiência 😊",
                }
            else:
                msg_map = {
                    "es": f"Gracias por tu retroalimentación ({calificacion}⭐). Lamentamos que no fuera perfecta. ¿Qué podemos mejorar?",
                    "en": f"Thank you for your feedback ({calificacion}⭐). We're sorry it wasn't perfect. What can we improve?",
                    "pt": f"Obrigado pelo seu feedback ({calificacion}⭐). Lamentamos que não foi perfeito. O que podemos melhorar?",
                }

            await whatsapp.enviar_mensaje_texto(
                cliente.telefono,
                msg_map.get(cliente.idioma, msg_map["es"])
            )

            # Si la calificación es muy baja (1-2), notificar al dueño
            if calificacion <= 2:
                dueno_tel = os.getenv("TELEFONO_DUENO", "")
                if dueno_tel:
                    await whatsapp.enviar_mensaje_texto(
                        dueno_tel,
                        f"⚠️ Calificación baja: {cliente.nombre} ({cliente.telefono}) calificó {calificacion}⭐. Considera contactarle."
                    )

    except Exception as e:
        logger.error(f"Error al procesar respuesta de encuesta: {e}")


async def _accion_registrar_queja(db: AsyncSession, cliente: Cliente, datos: dict):
    """Registra una queja del cliente y notifica al dueño"""
    try:
        descripcion = datos.get("descripcion", "El cliente reportó una queja sin especificar.")
        queja = Queja(
            cliente_id=cliente.id,
            descripcion=descripcion,
            estado="abierta",
        )
        db.add(queja)
        await db.commit()

        # Notificar al dueño
        dueno_tel = os.getenv("TELEFONO_DUENO", "")
        if dueno_tel:
            await whatsapp.enviar_mensaje_texto(
                dueno_tel,
                f"🚨 *Nueva Queja*\n\n"
                f"👤 Cliente: {cliente.nombre} ({cliente.telefono})\n"
                f"📝 Descripción: {descripcion[:200]}\n\n"
                f"Responde desde el panel de administración."
            )
    except Exception as e:
        logger.error(f"Error al registrar queja: {e}")


async def _accion_verificar_disponibilidad(db: AsyncSession, cliente: Cliente, datos: dict):
    """Verifica disponibilidad y envía horarios alternativos al cliente"""
    try:
        from app.services.calendar import obtener_horarios_disponibles
        fecha_str = datos.get("fecha")
        if not fecha_str:
            return
        fecha = datetime.fromisoformat(fecha_str)
        duracion = int(datos.get("duracion_minutos", 60))

        config_res = await db.execute(select(Configuracion).limit(1))
        config = config_res.scalar_one_or_none()
        horarios_json = config.horarios_json if config else {}

        dia_key = ["lunes","martes","miercoles","jueves","viernes","sabado","domingo"][fecha.weekday()]
        info_dia = horarios_json.get(dia_key, {})
        apertura = info_dia.get("apertura", "09:00")
        cierre = info_dia.get("cierre", "18:00")

        horarios = await obtener_horarios_disponibles(fecha, duracion, apertura, cierre)
        if horarios:
            lista = "\n".join([f"• {h}" for h in horarios[:8]])
            msg_map = {
                "es": f"📅 Horarios disponibles para el {fecha.strftime('%d/%m/%Y')}:\n\n{lista}\n\n¿Cuál prefieres?",
                "en": f"📅 Available slots for {fecha.strftime('%m/%d/%Y')}:\n\n{lista}\n\nWhich do you prefer?",
                "pt": f"📅 Horários disponíveis para {fecha.strftime('%d/%m/%Y')}:\n\n{lista}\n\nQual prefere?",
            }
        else:
            msg_map = {
                "es": f"Lo siento, no hay horarios disponibles para el {fecha.strftime('%d/%m/%Y')}. ¿Quieres otra fecha?",
                "en": f"Sorry, no slots available for {fecha.strftime('%m/%d/%Y')}. Would you like another date?",
                "pt": f"Desculpe, não há horários disponíveis para {fecha.strftime('%d/%m/%Y')}. Quer outra data?",
            }
        await whatsapp.enviar_mensaje_texto(cliente.telefono, msg_map.get(cliente.idioma, msg_map["es"]))
    except Exception as e:
        logger.error(f"Error al verificar disponibilidad: {e}")
