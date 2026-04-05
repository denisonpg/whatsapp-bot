"""
Script de verificación de configuración.
Ejecutar antes del primer deploy para validar que todas las credenciales estén presentes.

Uso:
    python check_config.py
"""
import os
import sys
from dotenv import load_dotenv

load_dotenv()

VARIABLES_REQUERIDAS = [
    ("DATABASE_URL",        "Supabase — cadena de conexión PostgreSQL"),
    ("ANTHROPIC_API_KEY",   "Claude AI — clave de API de Anthropic"),
    ("META_WHATSAPP_TOKEN", "Meta — token de acceso de WhatsApp Business"),
    ("META_PHONE_NUMBER_ID","Meta — ID del número de teléfono"),
    ("META_VERIFY_TOKEN",   "Meta — token de verificación del webhook"),
    ("META_APP_SECRET",     "Meta — secreto de la app para validar HMAC"),
]

VARIABLES_OPCIONALES = [
    ("ELEVENLABS_API_KEY",   "ElevenLabs — voz de mujer (sin esto: solo texto)"),
    ("STRIPE_SECRET_KEY",    "Stripe — pagos (sin esto: no genera links de cobro)"),
    ("STRIPE_WEBHOOK_SECRET","Stripe — verificar webhooks de Stripe"),
    ("GOOGLE_CLIENT_ID",     "Google Calendar — sincronización de agenda"),
    ("GOOGLE_REFRESH_TOKEN", "Google Calendar — token de acceso persistente"),
    ("TELEFONO_DUENO",       "Teléfono del dueño para alertas y reportes"),
    ("NOMBRE_NEGOCIO",       "Nombre del negocio que usará el bot"),
]

def verificar():
    print("\n" + "="*60)
    print("  VERIFICACIÓN DE CONFIGURACIÓN — WhatsApp Bot API")
    print("="*60)

    errores = []
    advertencias = []

    print("\n🔴 VARIABLES REQUERIDAS:")
    for clave, descripcion in VARIABLES_REQUERIDAS:
        valor = os.getenv(clave, "")
        if valor:
            print(f"  ✅ {clave}")
        else:
            print(f"  ❌ {clave} — {descripcion}")
            errores.append(clave)

    print("\n🟡 VARIABLES OPCIONALES:")
    for clave, descripcion in VARIABLES_OPCIONALES:
        valor = os.getenv(clave, "")
        if valor:
            print(f"  ✅ {clave}")
        else:
            print(f"  ⚠️  {clave} — {descripcion}")
            advertencias.append(clave)

    print("\n" + "="*60)
    if errores:
        print(f"\n❌ FALTAN {len(errores)} VARIABLES REQUERIDAS:")
        for e in errores:
            print(f"   → {e}")
        print("\nAgrégalas a tu archivo .env antes de continuar.\n")
        sys.exit(1)
    else:
        print(f"\n✅ Todas las variables requeridas están configuradas.")
        if advertencias:
            print(f"⚠️  {len(advertencias)} variables opcionales no configuradas (funcionalidad reducida).")
        print("\n🚀 Puedes arrancar el servidor con:")
        print("   uvicorn app.main:app --reload\n")

if __name__ == "__main__":
    verificar()
