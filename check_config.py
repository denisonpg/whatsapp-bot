"""
Script de verificacion de configuracion.
Uso: python check_config.py
"""
import os
import sys
from dotenv import load_dotenv

load_dotenv()

VARIABLES_REQUERIDAS = [
    ("DATABASE_URL",         "Supabase - cadena de conexion PostgreSQL"),
    ("ANTHROPIC_API_KEY",    "Claude AI - clave de API de Anthropic"),
    ("META_WHATSAPP_TOKEN",  "Meta - token de acceso WhatsApp Business"),
    ("META_PHONE_NUMBER_ID", "Meta - ID del numero de telefono"),
    ("META_VERIFY_TOKEN",    "Meta - token de verificacion del webhook"),
    ("META_APP_SECRET",      "Meta - secreto de la app para validar HMAC"),
]

VARIABLES_OPCIONALES = [
    ("ELEVENLABS_API_KEY",    "ElevenLabs - voz de mujer (sin esto: solo texto)"),
    ("STRIPE_SECRET_KEY",     "Stripe - pagos (sin esto: no genera links de cobro)"),
    ("STRIPE_WEBHOOK_SECRET", "Stripe - verificar webhooks de Stripe"),
    ("GOOGLE_CLIENT_ID",      "Google Calendar - sincronizacion de agenda"),
    ("GOOGLE_REFRESH_TOKEN",  "Google Calendar - token de acceso persistente"),
    ("TELEFONO_DUENO",        "Telefono del dueno para alertas y reportes"),
    ("NOMBRE_NEGOCIO",        "Nombre del negocio"),
]

PENDIENTE = ("PENDIENTE", "", "PENDIENTE_PASSWORD", "PENDIENTE_VER_META_PORTAL")

def verificar():
    print("\n" + "="*60)
    print("  VERIFICACION DE CONFIGURACION - WhatsApp Bot API")
    print("="*60)

    errores = []
    advertencias = []

    print("\n[REQUERIDAS]")
    for clave, descripcion in VARIABLES_REQUERIDAS:
        valor = os.getenv(clave, "")
        if valor and valor not in PENDIENTE:
            print(f"  OK  {clave}")
        else:
            print(f"  FALTA  {clave} -- {descripcion}")
            errores.append(clave)

    print("\n[OPCIONALES]")
    for clave, descripcion in VARIABLES_OPCIONALES:
        valor = os.getenv(clave, "")
        if valor and valor not in PENDIENTE:
            print(f"  OK  {clave}")
        else:
            print(f"  PENDIENTE  {clave} -- {descripcion}")
            advertencias.append(clave)

    print("\n" + "="*60)
    if errores:
        print(f"\nFALTAN {len(errores)} VARIABLES REQUERIDAS:")
        for e in errores:
            print(f"   -> {e}")
        print()
        sys.exit(1)
    else:
        print(f"\nTodas las variables requeridas estan configuradas.")
        if advertencias:
            print(f"{len(advertencias)} variables opcionales pendientes (funcionalidad reducida).")
        print("\nArrancar servidor: uvicorn app.main:app --reload\n")

if __name__ == "__main__":
    verificar()
