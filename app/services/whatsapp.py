"""
Servicio para interactuar con la API de WhatsApp Business de Meta (Graph API v18.0)
"""
import os
import httpx
import logging
from typing import Optional

logger = logging.getLogger(__name__)

WHATSAPP_TOKEN = os.getenv("META_WHATSAPP_TOKEN", "")
PHONE_NUMBER_ID = os.getenv("META_PHONE_NUMBER_ID", "")
GRAPH_API_URL = f"https://graph.facebook.com/v18.0/{PHONE_NUMBER_ID}/messages"


async def enviar_mensaje_texto(telefono: str, mensaje: str) -> bool:
    """
    Envía un mensaje de texto a un número de WhatsApp.
    Retorna True si el envío fue exitoso.
    """
    try:
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": telefono,
            "type": "text",
            "text": {"preview_url": False, "body": mensaje},
        }
        headers = {
            "Authorization": f"Bearer {WHATSAPP_TOKEN}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            respuesta = await client.post(GRAPH_API_URL, json=payload, headers=headers)
            respuesta.raise_for_status()
            logger.info(f"Mensaje enviado a {telefono}: {respuesta.json()}")
            return True
    except httpx.HTTPStatusError as e:
        logger.error(f"Error HTTP al enviar mensaje a {telefono}: {e.response.text}")
        return False
    except Exception as e:
        logger.error(f"Error inesperado al enviar mensaje a {telefono}: {e}")
        return False


async def enviar_audio(telefono: str, audio_bytes: bytes, nombre_archivo: str = "respuesta.mp3") -> bool:
    """
    Sube un archivo de audio a Meta y lo envía como mensaje de voz a WhatsApp.
    Primero sube el archivo a la API de medios de Meta y luego envía el ID de media.
    """
    try:
        # Paso 1: Subir el audio a Meta Media API
        url_media = f"https://graph.facebook.com/v18.0/{PHONE_NUMBER_ID}/media"
        headers_media = {"Authorization": f"Bearer {WHATSAPP_TOKEN}"}

        async with httpx.AsyncClient(timeout=60.0) as client:
            files = {
                "file": (nombre_archivo, audio_bytes, "audio/mpeg"),
                "messaging_product": (None, "whatsapp"),
                "type": (None, "audio/mpeg"),
            }
            resp_media = await client.post(url_media, headers=headers_media, files=files)
            resp_media.raise_for_status()
            media_id = resp_media.json().get("id")

            if not media_id:
                logger.error("No se recibió ID de media de Meta")
                return False

            # Paso 2: Enviar mensaje de audio usando el media_id
            payload_audio = {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": telefono,
                "type": "audio",
                "audio": {"id": media_id},
            }
            headers_msg = {
                "Authorization": f"Bearer {WHATSAPP_TOKEN}",
                "Content-Type": "application/json",
            }
            resp_msg = await client.post(GRAPH_API_URL, json=payload_audio, headers=headers_msg)
            resp_msg.raise_for_status()
            logger.info(f"Audio enviado a {telefono}")
            return True

    except httpx.HTTPStatusError as e:
        logger.error(f"Error HTTP al enviar audio a {telefono}: {e.response.text}")
        return False
    except Exception as e:
        logger.error(f"Error inesperado al enviar audio a {telefono}: {e}")
        return False


async def enviar_imagen(telefono: str, imagen_url: str, caption: str = "") -> bool:
    """Envía una imagen mediante URL"""
    try:
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": telefono,
            "type": "image",
            "image": {"link": imagen_url, "caption": caption},
        }
        headers = {
            "Authorization": f"Bearer {WHATSAPP_TOKEN}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            respuesta = await client.post(GRAPH_API_URL, json=payload, headers=headers)
            respuesta.raise_for_status()
            return True
    except Exception as e:
        logger.error(f"Error al enviar imagen a {telefono}: {e}")
        return False


async def enviar_documento(telefono: str, doc_url: str, nombre: str, caption: str = "") -> bool:
    """Envía un documento PDF u otro archivo por WhatsApp"""
    try:
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": telefono,
            "type": "document",
            "document": {
                "link": doc_url,
                "filename": nombre,
                "caption": caption,
            },
        }
        headers = {
            "Authorization": f"Bearer {WHATSAPP_TOKEN}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            respuesta = await client.post(GRAPH_API_URL, json=payload, headers=headers)
            respuesta.raise_for_status()
            return True
    except Exception as e:
        logger.error(f"Error al enviar documento a {telefono}: {e}")
        return False


async def enviar_botones(telefono: str, mensaje: str, botones: list) -> bool:
    """
    Envía un mensaje con botones interactivos.
    botones = [{"id": "btn1", "titulo": "Opción 1"}, ...]
    """
    try:
        botones_formateados = [
            {"type": "reply", "reply": {"id": b["id"], "title": b["titulo"][:20]}}
            for b in botones[:3]  # Máximo 3 botones en WhatsApp
        ]
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": telefono,
            "type": "interactive",
            "interactive": {
                "type": "button",
                "body": {"text": mensaje},
                "action": {"buttons": botones_formateados},
            },
        }
        headers = {
            "Authorization": f"Bearer {WHATSAPP_TOKEN}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            respuesta = await client.post(GRAPH_API_URL, json=payload, headers=headers)
            respuesta.raise_for_status()
            return True
    except Exception as e:
        logger.error(f"Error al enviar botones a {telefono}: {e}")
        return False


async def enviar_lista(telefono: str, mensaje: str, opciones: list, titulo_boton: str = "Ver opciones") -> bool:
    """
    Envía un mensaje con lista de opciones interactiva.
    opciones = [{"id": "op1", "titulo": "Opción 1", "descripcion": "..."}, ...]
    """
    try:
        filas = [
            {
                "id": op["id"],
                "title": op["titulo"][:24],
                "description": op.get("descripcion", "")[:72],
            }
            for op in opciones[:10]  # Máximo 10 opciones
        ]
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": telefono,
            "type": "interactive",
            "interactive": {
                "type": "list",
                "body": {"text": mensaje},
                "action": {
                    "button": titulo_boton,
                    "sections": [{"title": "Opciones", "rows": filas}],
                },
            },
        }
        headers = {
            "Authorization": f"Bearer {WHATSAPP_TOKEN}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            respuesta = await client.post(GRAPH_API_URL, json=payload, headers=headers)
            respuesta.raise_for_status()
            return True
    except Exception as e:
        logger.error(f"Error al enviar lista a {telefono}: {e}")
        return False


async def marcar_leido(message_id: str) -> bool:
    """Marca un mensaje como leído"""
    try:
        payload = {
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": message_id,
        }
        headers = {
            "Authorization": f"Bearer {WHATSAPP_TOKEN}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(GRAPH_API_URL, json=payload, headers=headers)
            return resp.status_code == 200
    except Exception as e:
        logger.error(f"Error al marcar mensaje como leído: {e}")
        return False


async def obtener_url_media(media_id: str) -> Optional[str]:
    """Obtiene la URL de descarga de un archivo de media de WhatsApp"""
    try:
        url = f"https://graph.facebook.com/v18.0/{media_id}"
        headers = {"Authorization": f"Bearer {WHATSAPP_TOKEN}"}
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(url, headers=headers)
            resp.raise_for_status()
            return resp.json().get("url")
    except Exception as e:
        logger.error(f"Error al obtener URL de media {media_id}: {e}")
        return None


async def descargar_media(media_url: str) -> Optional[bytes]:
    """Descarga el contenido binario de un archivo de media"""
    try:
        headers = {"Authorization": f"Bearer {WHATSAPP_TOKEN}"}
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.get(media_url, headers=headers)
            resp.raise_for_status()
            return resp.content
    except Exception as e:
        logger.error(f"Error al descargar media: {e}")
        return None
