"""
Servicio de síntesis de voz con ElevenLabs.
Genera audio MP3 con voz femenina realista en múltiples idiomas.
"""
import os
import httpx
import logging
from typing import Optional

logger = logging.getLogger(__name__)

ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "")
# Rachel - voz femenina de ElevenLabs por defecto (multilingüe)
ELEVENLABS_VOICE_ID = os.getenv("ELEVENLABS_VOICE_ID", "EXAVITQu4vr4xnSDxMaL")
ELEVENLABS_API_URL = "https://api.elevenlabs.io/v1"


# Configuraciones de voz según idioma para mayor naturalidad
CONFIGURACIONES_VOZ = {
    "es": {
        "stability": 0.5,
        "similarity_boost": 0.75,
        "style": 0.3,
        "use_speaker_boost": True,
    },
    "en": {
        "stability": 0.5,
        "similarity_boost": 0.75,
        "style": 0.2,
        "use_speaker_boost": True,
    },
    "pt": {
        "stability": 0.5,
        "similarity_boost": 0.75,
        "style": 0.3,
        "use_speaker_boost": True,
    },
}


async def texto_a_voz(
    texto: str,
    idioma: str = "es",
    voice_id: Optional[str] = None,
) -> Optional[bytes]:
    """
    Convierte texto a audio MP3 usando ElevenLabs.

    Args:
        texto: Texto a sintetizar (máx ~2500 caracteres por petición)
        idioma: Código de idioma (es/en/pt)
        voice_id: ID de voz personalizado (usa el configurado por defecto)

    Returns:
        bytes del audio MP3, o None si falla
    """
    voz_id = voice_id or ELEVENLABS_VOICE_ID

    # Truncar texto si es muy largo para evitar errores
    if len(texto) > 2500:
        texto = texto[:2500] + "..."
        logger.warning("Texto truncado a 2500 caracteres para ElevenLabs")

    configuracion = CONFIGURACIONES_VOZ.get(idioma, CONFIGURACIONES_VOZ["es"])

    try:
        url = f"{ELEVENLABS_API_URL}/text-to-speech/{voz_id}"
        headers = {
            "xi-api-key": ELEVENLABS_API_KEY,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        }
        payload = {
            "text": texto,
            "model_id": "eleven_multilingual_v2",  # Modelo multilingüe para español/inglés/portugués
            "voice_settings": configuracion,
        }

        async with httpx.AsyncClient(timeout=60.0) as client:
            respuesta = await client.post(url, json=payload, headers=headers)
            respuesta.raise_for_status()

            if respuesta.headers.get("content-type", "").startswith("audio"):
                logger.info(f"Audio generado exitosamente: {len(respuesta.content)} bytes")
                return respuesta.content
            else:
                logger.error(f"Respuesta inesperada de ElevenLabs: {respuesta.text[:200]}")
                return None

    except httpx.HTTPStatusError as e:
        logger.error(f"Error HTTP en ElevenLabs ({e.response.status_code}): {e.response.text[:300]}")
        return None
    except httpx.TimeoutException:
        logger.error("Timeout al conectar con ElevenLabs")
        return None
    except Exception as e:
        logger.error(f"Error inesperado en ElevenLabs: {e}")
        return None


async def obtener_voces_disponibles() -> list:
    """
    Obtiene la lista de voces disponibles en la cuenta de ElevenLabs.
    Útil para cambiar la voz del bot desde la interfaz de administración.
    """
    try:
        url = f"{ELEVENLABS_API_URL}/voices"
        headers = {"xi-api-key": ELEVENLABS_API_KEY}

        async with httpx.AsyncClient(timeout=20.0) as client:
            respuesta = await client.get(url, headers=headers)
            respuesta.raise_for_status()
            datos = respuesta.json()
            return datos.get("voices", [])
    except Exception as e:
        logger.error(f"Error al obtener voces de ElevenLabs: {e}")
        return []


async def verificar_credenciales() -> bool:
    """Verifica que las credenciales de ElevenLabs sean válidas"""
    try:
        url = f"{ELEVENLABS_API_URL}/user"
        headers = {"xi-api-key": ELEVENLABS_API_KEY}

        async with httpx.AsyncClient(timeout=10.0) as client:
            respuesta = await client.get(url, headers=headers)
            return respuesta.status_code == 200
    except Exception:
        return False


async def generar_audio_reporte(texto_reporte: str, idioma: str = "es") -> Optional[bytes]:
    """
    Genera el audio del reporte semanal.
    Wrapper específico para reportes con configuración optimizada para lectura de datos.
    """
    # Para reportes, usar configuración más estable y clara
    voz_id = ELEVENLABS_VOICE_ID

    if not texto_reporte:
        return None

    logger.info(f"Generando audio de reporte ({len(texto_reporte)} chars) en idioma {idioma}")
    audio = await texto_a_voz(texto_reporte, idioma=idioma, voice_id=voz_id)

    if audio is None:
        logger.warning("Falló la generación de audio del reporte en ElevenLabs")

    return audio
