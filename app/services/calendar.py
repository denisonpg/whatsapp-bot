"""
Servicio de integración con Google Calendar.
Sincronización bidireccional de citas y bloqueo de horarios.
"""
import os
import logging
from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta
import pytz
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

logger = logging.getLogger(__name__)

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")
GOOGLE_REFRESH_TOKEN = os.getenv("GOOGLE_REFRESH_TOKEN", "")
GOOGLE_CALENDAR_ID = os.getenv("GOOGLE_CALENDAR_ID", "primary")

ZONA_HORARIA = pytz.timezone("America/Mexico_City")


def _obtener_credenciales() -> Optional[Credentials]:
    """
    Construye las credenciales de Google usando el refresh token almacenado.
    Renueva automáticamente el access token cuando expire.
    """
    try:
        credenciales = Credentials(
            token=None,
            refresh_token=GOOGLE_REFRESH_TOKEN,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=GOOGLE_CLIENT_ID,
            client_secret=GOOGLE_CLIENT_SECRET,
            scopes=["https://www.googleapis.com/auth/calendar"],
        )
        # Forzar renovación del token
        request = Request()
        credenciales.refresh(request)
        return credenciales
    except Exception as e:
        logger.error(f"Error al obtener credenciales de Google: {e}")
        return None


def _obtener_servicio():
    """Construye el cliente del API de Google Calendar"""
    credenciales = _obtener_credenciales()
    if not credenciales:
        raise ValueError("No se pudieron obtener las credenciales de Google Calendar")
    return build("calendar", "v3", credentials=credenciales, cache_discovery=False)


async def crear_evento(
    titulo: str,
    fecha_inicio: datetime,
    duracion_minutos: int,
    descripcion: str = "",
    invitados: Optional[List[str]] = None,
    color: Optional[str] = None,
) -> Optional[str]:
    """
    Crea un evento en Google Calendar.

    Args:
        titulo: Nombre del evento (ej: "Cita - María García")
        fecha_inicio: Fecha y hora de inicio
        duracion_minutos: Duración en minutos
        descripcion: Descripción del evento
        invitados: Lista de emails a invitar
        color: Color del evento (1-11)

    Returns:
        ID del evento creado, o None si falla
    """
    try:
        servicio = _obtener_servicio()

        # Convertir a UTC si no tiene zona horaria
        if fecha_inicio.tzinfo is None:
            fecha_inicio = ZONA_HORARIA.localize(fecha_inicio)

        fecha_fin = fecha_inicio + timedelta(minutes=duracion_minutos)

        evento = {
            "summary": titulo,
            "description": descripcion,
            "start": {
                "dateTime": fecha_inicio.isoformat(),
                "timeZone": "America/Mexico_City",
            },
            "end": {
                "dateTime": fecha_fin.isoformat(),
                "timeZone": "America/Mexico_City",
            },
            "reminders": {
                "useDefault": False,
                "overrides": [
                    {"method": "popup", "minutes": 60},
                    {"method": "popup", "minutes": 15},
                ],
            },
        }

        # Agregar invitados si se especificaron emails
        if invitados:
            evento["attendees"] = [{"email": email} for email in invitados if email]

        # Agregar color si se especificó
        if color:
            evento["colorId"] = str(color)

        resultado = servicio.events().insert(
            calendarId=GOOGLE_CALENDAR_ID,
            body=evento,
            sendUpdates="all" if invitados else "none",
        ).execute()

        event_id = resultado.get("id")
        logger.info(f"Evento creado en Google Calendar: {event_id}")
        return event_id

    except HttpError as e:
        logger.error(f"Error HTTP en Google Calendar al crear evento: {e}")
        return None
    except ValueError as e:
        logger.error(f"Error de credenciales de Google: {e}")
        return None
    except Exception as e:
        logger.error(f"Error inesperado al crear evento en Google Calendar: {e}")
        return None


async def actualizar_evento(
    event_id: str,
    titulo: Optional[str] = None,
    fecha_inicio: Optional[datetime] = None,
    duracion_minutos: Optional[int] = None,
    descripcion: Optional[str] = None,
) -> bool:
    """Actualiza un evento existente en Google Calendar"""
    try:
        servicio = _obtener_servicio()

        # Obtener evento actual
        evento_actual = servicio.events().get(
            calendarId=GOOGLE_CALENDAR_ID, eventId=event_id
        ).execute()

        # Actualizar campos que se pasaron
        if titulo:
            evento_actual["summary"] = titulo
        if descripcion is not None:
            evento_actual["description"] = descripcion
        if fecha_inicio:
            if fecha_inicio.tzinfo is None:
                fecha_inicio = ZONA_HORARIA.localize(fecha_inicio)
            evento_actual["start"] = {
                "dateTime": fecha_inicio.isoformat(),
                "timeZone": "America/Mexico_City",
            }
            if duracion_minutos:
                fecha_fin = fecha_inicio + timedelta(minutes=duracion_minutos)
                evento_actual["end"] = {
                    "dateTime": fecha_fin.isoformat(),
                    "timeZone": "America/Mexico_City",
                }

        servicio.events().update(
            calendarId=GOOGLE_CALENDAR_ID,
            eventId=event_id,
            body=evento_actual,
            sendUpdates="all",
        ).execute()

        logger.info(f"Evento {event_id} actualizado en Google Calendar")
        return True

    except HttpError as e:
        logger.error(f"Error al actualizar evento en Google Calendar: {e}")
        return False
    except Exception as e:
        logger.error(f"Error inesperado al actualizar evento: {e}")
        return False


async def cancelar_evento(event_id: str) -> bool:
    """Cancela/elimina un evento de Google Calendar"""
    try:
        servicio = _obtener_servicio()
        servicio.events().delete(
            calendarId=GOOGLE_CALENDAR_ID,
            eventId=event_id,
            sendUpdates="all",
        ).execute()
        logger.info(f"Evento {event_id} eliminado de Google Calendar")
        return True
    except HttpError as e:
        if e.resp.status == 404:
            logger.warning(f"Evento {event_id} no encontrado en Google Calendar")
            return True  # Considerarlo exitoso si ya no existe
        logger.error(f"Error al eliminar evento de Google Calendar: {e}")
        return False
    except Exception as e:
        logger.error(f"Error inesperado al eliminar evento: {e}")
        return False


async def verificar_disponibilidad(
    fecha_inicio: datetime,
    duracion_minutos: int,
    empleado_email: Optional[str] = None,
) -> bool:
    """
    Verifica si hay disponibilidad en el calendario para una fecha/hora dada.

    Returns:
        True si está disponible, False si hay conflicto
    """
    try:
        servicio = _obtener_servicio()

        if fecha_inicio.tzinfo is None:
            fecha_inicio = ZONA_HORARIA.localize(fecha_inicio)
        fecha_fin = fecha_inicio + timedelta(minutes=duracion_minutos)

        # Consultar eventos en ese rango de tiempo
        eventos = servicio.events().list(
            calendarId=GOOGLE_CALENDAR_ID,
            timeMin=fecha_inicio.isoformat(),
            timeMax=fecha_fin.isoformat(),
            singleEvents=True,
            orderBy="startTime",
        ).execute()

        items = eventos.get("items", [])
        if items:
            logger.info(f"Conflicto encontrado: {len(items)} evento(s) en el horario solicitado")
            return False
        return True

    except Exception as e:
        logger.error(f"Error al verificar disponibilidad en Google Calendar: {e}")
        # Si falla Google Calendar, asumir disponible (no bloquear cita)
        return True


async def obtener_eventos_dia(fecha: datetime) -> List[Dict[str, Any]]:
    """
    Obtiene todos los eventos de un día específico del calendario.

    Returns:
        Lista de eventos con título, hora inicio y fin
    """
    try:
        servicio = _obtener_servicio()

        if fecha.tzinfo is None:
            fecha = ZONA_HORARIA.localize(fecha)

        inicio_dia = fecha.replace(hour=0, minute=0, second=0, microsecond=0)
        fin_dia = inicio_dia + timedelta(days=1)

        eventos = servicio.events().list(
            calendarId=GOOGLE_CALENDAR_ID,
            timeMin=inicio_dia.isoformat(),
            timeMax=fin_dia.isoformat(),
            singleEvents=True,
            orderBy="startTime",
        ).execute()

        resultado = []
        for item in eventos.get("items", []):
            inicio = item.get("start", {})
            fin = item.get("end", {})
            resultado.append({
                "id": item.get("id"),
                "titulo": item.get("summary", "Sin título"),
                "inicio": inicio.get("dateTime", inicio.get("date", "")),
                "fin": fin.get("dateTime", fin.get("date", "")),
                "descripcion": item.get("description", ""),
            })

        return resultado
    except Exception as e:
        logger.error(f"Error al obtener eventos del día: {e}")
        return []


async def obtener_horarios_disponibles(
    fecha: datetime,
    duracion_minutos: int,
    hora_apertura: str = "09:00",
    hora_cierre: str = "18:00",
) -> List[str]:
    """
    Calcula los horarios disponibles en un día dado, restando los eventos existentes.

    Returns:
        Lista de horarios disponibles en formato "HH:MM"
    """
    try:
        # Obtener eventos del día
        eventos_del_dia = await obtener_eventos_dia(fecha)

        # Generar todos los slots posibles cada 30 minutos
        slots_posibles = []
        hora_actual = datetime.strptime(hora_apertura, "%H:%M")
        hora_limite = datetime.strptime(hora_cierre, "%H:%M")
        duracion_delta = timedelta(minutes=duracion_minutos)

        while hora_actual + duracion_delta <= hora_limite:
            slots_posibles.append(hora_actual.strftime("%H:%M"))
            hora_actual += timedelta(minutes=30)

        # Filtrar slots que se solapan con eventos existentes
        slots_disponibles = []
        for slot in slots_posibles:
            slot_inicio = ZONA_HORARIA.localize(
                fecha.replace(
                    hour=int(slot[:2]),
                    minute=int(slot[3:]),
                    second=0,
                    microsecond=0,
                )
            )
            slot_fin = slot_inicio + timedelta(minutes=duracion_minutos)
            hay_conflicto = False

            for evento in eventos_del_dia:
                if not evento.get("inicio"):
                    continue
                try:
                    ev_inicio = datetime.fromisoformat(evento["inicio"])
                    ev_fin = datetime.fromisoformat(evento["fin"])
                    if not ev_inicio.tzinfo:
                        ev_inicio = ZONA_HORARIA.localize(ev_inicio)
                    if not ev_fin.tzinfo:
                        ev_fin = ZONA_HORARIA.localize(ev_fin)

                    if slot_inicio < ev_fin and slot_fin > ev_inicio:
                        hay_conflicto = True
                        break
                except Exception:
                    continue

            if not hay_conflicto:
                slots_disponibles.append(slot)

        return slots_disponibles

    except Exception as e:
        logger.error(f"Error al calcular horarios disponibles: {e}")
        return []
