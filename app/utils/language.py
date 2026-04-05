"""
Utilidades de detección y gestión de idiomas.
Detecta automáticamente español, inglés y portugués.
"""
import logging
from typing import Optional

logger = logging.getLogger(__name__)

# Intentar importar langdetect (más preciso)
try:
    from langdetect import detect, DetectorFactory
    DetectorFactory.seed = 0  # Resultados deterministas
    LANGDETECT_DISPONIBLE = True
except ImportError:
    LANGDETECT_DISPONIBLE = False
    logger.warning("langdetect no disponible, usando detección básica por palabras clave")

# Palabras clave por idioma para detección de fallback
PALABRAS_CLAVE = {
    "es": [
        "hola", "quiero", "necesito", "cita", "ayuda", "gracias", "por favor",
        "buenos", "dias", "tardes", "noches", "como", "cuando", "donde", "que",
        "puedo", "tengo", "hay", "servicio", "precio", "costo", "cuanto",
        "cancelar", "reprogramar", "pagar", "informacion",
    ],
    "en": [
        "hello", "hi", "want", "need", "appointment", "help", "thank", "please",
        "good", "morning", "afternoon", "how", "when", "where", "what", "which",
        "can", "have", "there", "service", "price", "cost", "much",
        "cancel", "reschedule", "pay", "information",
    ],
    "pt": [
        "ola", "olá", "quero", "preciso", "consulta", "ajuda", "obrigado",
        "por favor", "bom", "dia", "tarde", "noite", "como", "quando", "onde",
        "qual", "posso", "tenho", "tem", "serviço", "preço", "custo", "quanto",
        "cancelar", "remarcar", "pagar", "informação",
    ],
}

IDIOMAS_SOPORTADOS = ["es", "en", "pt"]
IDIOMA_DEFECTO = "es"


def detectar_idioma(texto: str, idioma_previo: Optional[str] = None) -> str:
    """
    Detecta el idioma de un texto.
    Prioridad: langdetect → palabras clave → idioma previo → español

    Args:
        texto: Texto a analizar
        idioma_previo: Idioma conocido del cliente (del historial)

    Returns:
        Código de idioma: "es", "en" o "pt"
    """
    if not texto or len(texto.strip()) < 3:
        return idioma_previo or IDIOMA_DEFECTO

    texto_lower = texto.lower().strip()

    # Método 1: usar langdetect si está disponible
    if LANGDETECT_DISPONIBLE:
        try:
            idioma_detectado = detect(texto_lower)
            # Mapear al idioma soportado más cercano
            if idioma_detectado in IDIOMAS_SOPORTADOS:
                return idioma_detectado
            # Variantes de español
            if idioma_detectado in ["ca", "gl", "eu"]:
                return "es"
            # Si no es ninguno de los soportados, continuar con fallback
        except Exception:
            pass

    # Método 2: conteo de palabras clave
    puntuaciones = {idioma: 0 for idioma in IDIOMAS_SOPORTADOS}
    for idioma, palabras in PALABRAS_CLAVE.items():
        for palabra in palabras:
            if palabra in texto_lower:
                puntuaciones[idioma] += 1

    max_puntos = max(puntuaciones.values())
    if max_puntos > 0:
        idioma_ganador = max(puntuaciones, key=puntuaciones.get)
        return idioma_ganador

    # Método 3: Usar el idioma previo del cliente
    if idioma_previo and idioma_previo in IDIOMAS_SOPORTADOS:
        return idioma_previo

    # Defecto: español
    return IDIOMA_DEFECTO


def es_numero_respuesta(texto: str) -> Optional[int]:
    """
    Detecta si el cliente está respondiendo con un número (para encuestas).

    Returns:
        El número si se detectó, None si no
    """
    texto = texto.strip()
    if texto.isdigit():
        numero = int(texto)
        if 1 <= numero <= 5:
            return numero
    return None


def es_respuesta_afirmativa(texto: str, idioma: str = "es") -> bool:
    """Detecta si el cliente confirmó algo (sí, yes, sim, etc.)"""
    respuestas_afirmativas = {
        "es": ["si", "sí", "claro", "por supuesto", "exacto", "correcto", "ok", "dale", "va", "adelante"],
        "en": ["yes", "yeah", "sure", "correct", "ok", "right", "go ahead", "yep"],
        "pt": ["sim", "claro", "certo", "correto", "ok", "pode ser", "isso"],
    }
    texto_lower = texto.lower().strip()
    afirmaciones = respuestas_afirmativas.get(idioma, respuestas_afirmativas["es"])
    return any(af in texto_lower for af in afirmaciones)


def es_respuesta_negativa(texto: str, idioma: str = "es") -> bool:
    """Detecta si el cliente negó algo (no, not, não, etc.)"""
    respuestas_negativas = {
        "es": ["no", "nope", "para nada", "negativo", "cancelar", "olvídalo", "olvida"],
        "en": ["no", "nope", "not", "cancel", "forget it", "never mind"],
        "pt": ["não", "nao", "negativo", "cancelar", "deixa", "esquece"],
    }
    texto_lower = texto.lower().strip()
    negaciones = respuestas_negativas.get(idioma, respuestas_negativas["es"])
    return any(neg in texto_lower for neg in negaciones)


def traducir_estado_cita(estado: str, idioma: str = "es") -> str:
    """Traduce el estado de una cita al idioma del cliente"""
    traducciones = {
        "es": {
            "pendiente": "pendiente",
            "confirmada": "confirmada",
            "cancelada": "cancelada",
            "completada": "completada",
            "en_espera": "en lista de espera",
        },
        "en": {
            "pendiente": "pending",
            "confirmada": "confirmed",
            "cancelada": "cancelled",
            "completada": "completed",
            "en_espera": "on waiting list",
        },
        "pt": {
            "pendiente": "pendente",
            "confirmada": "confirmada",
            "cancelada": "cancelada",
            "completada": "concluída",
            "en_espera": "em lista de espera",
        },
    }
    return traducciones.get(idioma, traducciones["es"]).get(estado, estado)


def formatear_horarios(horarios_json: dict, idioma: str = "es") -> str:
    """Formatea el JSON de horarios en texto legible para el cliente"""
    dias = {
        "es": {
            "lunes": "Lunes", "martes": "Martes", "miercoles": "Miércoles",
            "jueves": "Jueves", "viernes": "Viernes", "sabado": "Sábado",
            "domingo": "Domingo",
        },
        "en": {
            "lunes": "Monday", "martes": "Tuesday", "miercoles": "Wednesday",
            "jueves": "Thursday", "viernes": "Friday", "sabado": "Saturday",
            "domingo": "Sunday",
        },
        "pt": {
            "lunes": "Segunda", "martes": "Terça", "miercoles": "Quarta",
            "jueves": "Quinta", "viernes": "Sexta", "sabado": "Sábado",
            "domingo": "Domingo",
        },
    }
    nombres_dias = dias.get(idioma, dias["es"])
    cerrado = {"es": "Cerrado", "en": "Closed", "pt": "Fechado"}

    lineas = []
    for dia_key, info in horarios_json.items():
        nombre_dia = nombres_dias.get(dia_key, dia_key.capitalize())
        if info.get("activo", False):
            lineas.append(f"{nombre_dia}: {info.get('apertura', '09:00')} - {info.get('cierre', '18:00')}")
        else:
            lineas.append(f"{nombre_dia}: {cerrado.get(idioma, 'Cerrado')}")

    return "\n".join(lineas)
