"""
Servicio de inteligencia artificial con Claude (Anthropic API).
Procesa mensajes de clientes, detecta intenciones y genera respuestas.
"""
import os
import json
import logging
from typing import Optional, List, Dict, Any
import anthropic
from app.models.pydantic_models import RespuestaIA

logger = logging.getLogger(__name__)

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
MODELO_CLAUDE = "claude-sonnet-4-20250514"

# Cliente global de Anthropic (reutilizable)
cliente_anthropic = anthropic.AsyncAnthropic(api_key=ANTHROPIC_API_KEY)


def construir_system_prompt(
    idioma: str,
    nombre_negocio: str,
    servicios: str,
    horarios: str,
    citas_hoy: str,
    historial_resumen: str,
    nombre_cliente: str = "Cliente",
    configuracion_extra: Optional[Dict] = None,
) -> str:
    """
    Construye el system prompt dinámico para Claude con el contexto completo del negocio.
    """
    idiomas_mapa = {
        "es": "español",
        "en": "inglés",
        "pt": "portugués",
    }
    idioma_nombre = idiomas_mapa.get(idioma, "español")

    descuentos = ""
    if configuracion_extra and "descuentos_json" in configuracion_extra:
        desc = configuracion_extra["descuentos_json"]
        if desc:
            descuentos = f"Descuentos disponibles: referido={desc.get('referido', 10)}%, cumpleaños={desc.get('cumpleanos', 15)}%"

    prompt = f"""Eres Nova, asistente virtual profesional, cálida y eficiente de {nombre_negocio}.
Tu personalidad: amigable, empática, concisa y siempre dispuesta a ayudar.
Siempre hablas en {idioma_nombre} sin excepción.
El cliente se llama: {nombre_cliente}

INFORMACIÓN DEL NEGOCIO:
- Servicios disponibles: {servicios}
- Horarios de atención: {horarios}
- {descuentos}

CONTEXTO DE HOY:
- Citas agendadas hoy: {citas_hoy}
- Historial del cliente: {historial_resumen}

INSTRUCCIONES CRÍTICAS:
1. Responde SIEMPRE en formato JSON válido, sin texto adicional fuera del JSON.
2. Detecta la intención exacta del cliente.
3. Si el cliente pide una cita, solicita: servicio, fecha/hora, empleado preferido (opcional).
4. Si quiere cancelar o reprogramar, pide el ID o detalles de la cita.
5. Si pregunta precios o servicios, responde con la información disponible.
6. Si pide respuesta por voz (audio), coloca "voz": true en el JSON.
7. Sé concisa: máximo 3 oraciones en la respuesta al cliente.
8. Si no puedes hacer algo, explícalo amablemente y ofrece alternativas.
9. Nunca inventes información sobre precios, disponibilidad o políticas.

FORMATO DE RESPUESTA OBLIGATORIO (JSON):
{{
  "respuesta": "texto para el cliente en {idioma_nombre}",
  "intencion": "cita|cancelar|reprogramar|pagar|consulta|inventario|referido|queja|encuesta|asistencia|reporte|otro",
  "accion": "crear_cita|cancelar_cita|reprogramar_cita|registrar_pago|generar_link_pago|verificar_disponibilidad|enviar_catalogo|procesar_referido|registrar_queja|null",
  "datos": {{}},
  "voz": false
}}

EJEMPLOS DE INTENCIONES:
- "quiero una cita mañana" → intencion: "cita", accion: "crear_cita"
- "cancela mi cita" → intencion: "cancelar", accion: "cancelar_cita"
- "cuánto cuesta X" → intencion: "consulta", accion: "null"
- "quiero pagar" → intencion: "pagar", accion: "generar_link_pago"
- "tengo un problema con" → intencion: "queja", accion: "registrar_queja"
- "quiero recomendar a un amigo" → intencion: "referido", accion: "procesar_referido"
"""
    return prompt


async def procesar_mensaje(
    mensaje_usuario: str,
    historial: List[Dict[str, str]],
    idioma: str,
    nombre_negocio: str,
    servicios: str,
    horarios: str,
    citas_hoy: str,
    historial_resumen: str,
    nombre_cliente: str = "Cliente",
    configuracion_extra: Optional[Dict] = None,
) -> RespuestaIA:
    """
    Procesa un mensaje del usuario con Claude y retorna la respuesta estructurada.

    Args:
        mensaje_usuario: Texto del cliente
        historial: Lista de mensajes anteriores [{"role": "user/assistant", "content": "..."}]
        idioma: Código de idioma detectado (es/en/pt)
        nombre_negocio: Nombre del negocio
        servicios: Descripción de servicios disponibles
        horarios: Horarios de atención formateados
        citas_hoy: Resumen de citas del día
        historial_resumen: Resumen del historial del cliente
        nombre_cliente: Nombre del cliente
        configuracion_extra: Configuración adicional del negocio

    Returns:
        RespuestaIA con la respuesta estructurada
    """
    try:
        system_prompt = construir_system_prompt(
            idioma=idioma,
            nombre_negocio=nombre_negocio,
            servicios=servicios,
            horarios=horarios,
            citas_hoy=citas_hoy,
            historial_resumen=historial_resumen,
            nombre_cliente=nombre_cliente,
            configuracion_extra=configuracion_extra,
        )

        # Construir historial en formato Anthropic (máximo últimos 20 mensajes para no exceder tokens)
        mensajes_api = []
        for msg in historial[-20:]:
            role = "user" if msg.get("rol") == "usuario" else "assistant"
            mensajes_api.append({"role": role, "content": msg.get("mensaje", "")})

        # Agregar mensaje actual del usuario
        mensajes_api.append({"role": "user", "content": mensaje_usuario})

        # Llamar a la API de Claude
        respuesta = await cliente_anthropic.messages.create(
            model=MODELO_CLAUDE,
            max_tokens=1024,
            system=system_prompt,
            messages=mensajes_api,
        )

        contenido_raw = respuesta.content[0].text.strip()

        # Extraer JSON de la respuesta (puede venir con texto extra a veces)
        json_inicio = contenido_raw.find("{")
        json_fin = contenido_raw.rfind("}") + 1
        if json_inicio >= 0 and json_fin > json_inicio:
            contenido_json = contenido_raw[json_inicio:json_fin]
            datos = json.loads(contenido_json)
        else:
            raise ValueError("No se encontró JSON en la respuesta de Claude")

        return RespuestaIA(
            respuesta=datos.get("respuesta", "Entendido, te ayudo en un momento."),
            intencion=datos.get("intencion", "otro"),
            accion=datos.get("accion"),
            datos=datos.get("datos", {}),
            voz=datos.get("voz", False),
            idioma=idioma,
        )

    except json.JSONDecodeError as e:
        logger.error(f"Error al parsear JSON de Claude: {e}. Respuesta: {contenido_raw}")
        # Respuesta de fallback cuando el JSON es inválido
        return RespuestaIA(
            respuesta=_respuesta_fallback(idioma),
            intencion="otro",
            accion=None,
            datos={},
            voz=False,
        )
    except anthropic.APIError as e:
        logger.error(f"Error en API de Anthropic: {e}")
        return RespuestaIA(
            respuesta=_respuesta_fallback(idioma),
            intencion="otro",
            accion=None,
            datos={},
            voz=False,
        )
    except Exception as e:
        logger.error(f"Error inesperado en claude_ai: {e}")
        return RespuestaIA(
            respuesta=_respuesta_fallback(idioma),
            intencion="otro",
            accion=None,
            datos={},
            voz=False,
        )


def _respuesta_fallback(idioma: str) -> str:
    """Respuesta de fallback según idioma cuando hay errores"""
    respuestas = {
        "es": "Disculpa, tuve un pequeño problema. ¿Podrías repetir tu mensaje, por favor?",
        "en": "Sorry, I had a small issue. Could you please repeat your message?",
        "pt": "Desculpe, tive um pequeno problema. Poderia repetir sua mensagem, por favor?",
    }
    return respuestas.get(idioma, respuestas["es"])


async def generar_reporte_voz(
    datos_reporte: Dict[str, Any],
    nombre_negocio: str,
    periodo: str,
    idioma: str = "es",
) -> str:
    """
    Genera el texto del reporte semanal para convertir a audio con ElevenLabs.

    Returns:
        Texto del reporte listo para sintetizar en voz
    """
    try:
        prompt_reporte = f"""Genera un reporte ejecutivo breve en {idioma} para ser leído en audio.
Negocio: {nombre_negocio}
Período: {periodo}
Datos:
{json.dumps(datos_reporte, ensure_ascii=False, indent=2)}

El reporte debe:
1. Durar máximo 60 segundos al ser leído
2. Mencionar los datos más importantes
3. Ser positivo y motivacional
4. Usar un tono profesional pero amigable
5. NO incluir números de formato difícil de pronunciar
6. Responder SOLO con el texto del reporte, sin JSON ni formato extra"""

        respuesta = await cliente_anthropic.messages.create(
            model=MODELO_CLAUDE,
            max_tokens=500,
            messages=[{"role": "user", "content": prompt_reporte}],
        )
        return respuesta.content[0].text.strip()
    except Exception as e:
        logger.error(f"Error al generar texto de reporte: {e}")
        # Texto de fallback para el reporte
        return (
            f"Reporte de {nombre_negocio} para el período {periodo}. "
            f"Total de citas: {datos_reporte.get('total_citas', 0)}. "
            f"Ingresos del período: {datos_reporte.get('total_ingresos', 0)} pesos. "
            f"¡Gracias a todos por su dedicación!"
        )


async def analizar_sentimiento(texto: str, idioma: str = "es") -> Dict[str, Any]:
    """
    Analiza el sentimiento de un mensaje de cliente para detectar quejas o insatisfacción.

    Returns:
        {"sentimiento": "positivo|negativo|neutral", "urgencia": "alta|media|baja", "requiere_atencion": bool}
    """
    try:
        prompt = f"""Analiza el sentimiento del siguiente mensaje en {idioma}:
"{texto}"

Responde en JSON:
{{"sentimiento": "positivo|negativo|neutral", "urgencia": "alta|media|baja", "requiere_atencion": true|false, "razon": "breve explicación"}}"""

        respuesta = await cliente_anthropic.messages.create(
            model=MODELO_CLAUDE,
            max_tokens=200,
            messages=[{"role": "user", "content": prompt}],
        )
        contenido = respuesta.content[0].text.strip()
        json_inicio = contenido.find("{")
        json_fin = contenido.rfind("}") + 1
        return json.loads(contenido[json_inicio:json_fin])
    except Exception as e:
        logger.error(f"Error al analizar sentimiento: {e}")
        return {"sentimiento": "neutral", "urgencia": "baja", "requiere_atencion": False}
