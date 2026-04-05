"""
Servicio de pagos con Stripe.
Genera links de pago, procesa webhooks y genera facturas en PDF.
"""
import os
import logging
from typing import Optional, Dict, Any
import stripe
from datetime import datetime

logger = logging.getLogger(__name__)

STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY", "")
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "")
BASE_URL = os.getenv("BASE_URL", "https://mi-api.onrender.com")

# Inicializar cliente de Stripe
stripe.api_key = STRIPE_SECRET_KEY


async def crear_link_pago(
    monto: float,
    concepto: str,
    cliente_nombre: str,
    cliente_email: Optional[str] = None,
    metadata: Optional[Dict[str, str]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Crea un Payment Link de Stripe para cobrar al cliente.

    Args:
        monto: Monto en pesos mexicanos (se convierte a centavos)
        concepto: Descripción del pago
        cliente_nombre: Nombre del cliente
        cliente_email: Email del cliente (opcional, para enviar recibo)
        metadata: Datos adicionales (cita_id, cliente_id, etc.)

    Returns:
        {"url": "...", "payment_intent": "...", "payment_link_id": "..."} o None
    """
    try:
        # Convertir a centavos (Stripe usa centavos)
        monto_centavos = int(monto * 100)

        # Crear precio dinámico en Stripe
        precio = stripe.Price.create(
            unit_amount=monto_centavos,
            currency="mxn",
            product_data={
                "name": concepto,
                "description": f"Pago de {cliente_nombre}",
            },
        )

        # Crear el Payment Link
        datos_link = {
            "line_items": [{"price": precio.id, "quantity": 1}],
            "after_completion": {
                "type": "redirect",
                "redirect": {"url": f"{BASE_URL}/pago-exitoso"},
            },
        }

        # Agregar metadata si se proporcionó
        if metadata:
            datos_link["metadata"] = metadata

        # Agregar email del cliente si está disponible
        if cliente_email:
            datos_link["customer_creation"] = "if_required"

        payment_link = stripe.PaymentLink.create(**datos_link)

        logger.info(f"Payment Link creado: {payment_link.id} para ${monto} MXN")
        return {
            "url": payment_link.url,
            "payment_link_id": payment_link.id,
        }

    except stripe.error.StripeError as e:
        logger.error(f"Error de Stripe al crear link de pago: {e.user_message}")
        return None
    except Exception as e:
        logger.error(f"Error inesperado al crear link de pago: {e}")
        return None


async def crear_sesion_pago(
    monto: float,
    concepto: str,
    cliente_nombre: str,
    cliente_email: Optional[str] = None,
    pago_id: Optional[int] = None,
    cita_id: Optional[int] = None,
) -> Optional[Dict[str, str]]:
    """
    Crea una sesión de Checkout de Stripe (alternativa al Payment Link).
    Más adecuada cuando necesitas el Payment Intent ID para rastreo.

    Returns:
        {"url": "...", "session_id": "...", "payment_intent": "..."}
    """
    try:
        monto_centavos = int(monto * 100)

        datos_sesion = {
            "payment_method_types": ["card"],
            "line_items": [
                {
                    "price_data": {
                        "currency": "mxn",
                        "product_data": {"name": concepto},
                        "unit_amount": monto_centavos,
                    },
                    "quantity": 1,
                }
            ],
            "mode": "payment",
            "success_url": f"{BASE_URL}/pago-exitoso?session_id={{CHECKOUT_SESSION_ID}}",
            "cancel_url": f"{BASE_URL}/pago-cancelado",
            "metadata": {
                "cliente_nombre": cliente_nombre,
                "pago_id": str(pago_id) if pago_id else "",
                "cita_id": str(cita_id) if cita_id else "",
            },
        }

        if cliente_email:
            datos_sesion["customer_email"] = cliente_email

        sesion = stripe.checkout.Session.create(**datos_sesion)

        return {
            "url": sesion.url,
            "session_id": sesion.id,
            "payment_intent": sesion.payment_intent,
        }

    except stripe.error.StripeError as e:
        logger.error(f"Error de Stripe al crear sesión de pago: {e.user_message}")
        return None
    except Exception as e:
        logger.error(f"Error inesperado al crear sesión de pago: {e}")
        return None


def verificar_webhook_stripe(payload: bytes, signature: str) -> Optional[stripe.Event]:
    """
    Verifica la firma del webhook de Stripe y retorna el evento.

    Args:
        payload: Cuerpo raw del request
        signature: Header 'Stripe-Signature'

    Returns:
        Evento de Stripe verificado, o None si la firma es inválida
    """
    try:
        evento = stripe.Webhook.construct_event(
            payload, signature, STRIPE_WEBHOOK_SECRET
        )
        return evento
    except stripe.error.SignatureVerificationError as e:
        logger.error(f"Firma de webhook de Stripe inválida: {e}")
        return None
    except Exception as e:
        logger.error(f"Error al verificar webhook de Stripe: {e}")
        return None


async def obtener_pago(payment_intent_id: str) -> Optional[Dict[str, Any]]:
    """Obtiene los detalles de un Payment Intent de Stripe"""
    try:
        pi = stripe.PaymentIntent.retrieve(payment_intent_id)
        return {
            "id": pi.id,
            "monto": pi.amount / 100,  # Convertir centavos a pesos
            "estado": pi.status,
            "moneda": pi.currency,
            "metadata": pi.metadata,
        }
    except stripe.error.StripeError as e:
        logger.error(f"Error al obtener Payment Intent {payment_intent_id}: {e.user_message}")
        return None
    except Exception as e:
        logger.error(f"Error inesperado al obtener pago: {e}")
        return None


async def reembolsar_pago(payment_intent_id: str, monto_parcial: Optional[float] = None) -> bool:
    """
    Reembolsa un pago completo o parcial.

    Args:
        payment_intent_id: ID del Payment Intent de Stripe
        monto_parcial: Si se especifica, reembolsa solo esa cantidad en pesos

    Returns:
        True si el reembolso fue exitoso
    """
    try:
        datos_reembolso: Dict[str, Any] = {"payment_intent": payment_intent_id}
        if monto_parcial:
            datos_reembolso["amount"] = int(monto_parcial * 100)

        stripe.Refund.create(**datos_reembolso)
        logger.info(f"Reembolso procesado para Payment Intent {payment_intent_id}")
        return True
    except stripe.error.StripeError as e:
        logger.error(f"Error al procesar reembolso: {e.user_message}")
        return False
    except Exception as e:
        logger.error(f"Error inesperado al reembolsar: {e}")
        return False
