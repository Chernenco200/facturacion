"""
Facebook Messenger en el mismo chatbot (13/12/2026).

Los mensajes que llegan a la página de Facebook de Óptica IC entran por
/webhook/facebook/ y pasan por el MISMO bot que WhatsApp (responder_mensaje).
La conversación se guarda con numero = "fb:<PSID>" (el id que Messenger da a
cada persona para esta página), así que aparece en la misma bandeja.

Variables de entorno en Heroku (Settings › Config Vars):
  MESSENGER_PAGE_TOKEN    token de acceso de la página (obligatorio)
  FACEBOOK_VERIFY_TOKEN   texto para verificar el webhook (si no, el que ya estaba)
  META_APP_SECRET         clave secreta de la app: valida que los avisos vengan de Meta
  META_APP_ID             id de la app: para no duplicar los mensajes que envía el sistema

Reglas de Meta:
  - El bot responde dentro de las 24 h desde el último mensaje del cliente.
  - Un asesor puede responder hasta 7 días después con la etiqueta HUMAN_AGENT
    (requiere que Meta apruebe esa función).
  - Pasados los 7 días no se puede escribir: el cliente tiene que escribir primero.
"""
import hashlib
import hmac
import json
import os
from datetime import timedelta

import requests
from django.utils import timezone

GRAPH = "https://graph.facebook.com/v20.0"
PREFIJO = "fb:"


def psid_de(numero):
    return str(numero)[len(PREFIJO):] if str(numero).startswith(PREFIJO) else str(numero)


def numero_de(psid):
    return f"{PREFIJO}{psid}"


def _token():
    return os.environ.get("MESSENGER_PAGE_TOKEN", "")


# ---------------------------------------------------------------------------
# Envío
# ---------------------------------------------------------------------------

def _ultimo_entrante(numero):
    from .models import MensajeWhatsApp

    return (MensajeWhatsApp.objects.filter(numero=numero, tipo="ENTRANTE")
            .order_by("-creado").values_list("creado", flat=True).first())


def ventana(numero, ahora=None):
    """'RESPUESTA' (< 24 h), 'ASESOR' (< 7 días, con HUMAN_AGENT) o 'CERRADA'."""
    ultimo = _ultimo_entrante(numero)
    if not ultimo:
        return "CERRADA"
    pasado = (ahora or timezone.now()) - ultimo
    if pasado < timedelta(hours=24):
        return "RESPUESTA"
    if pasado < timedelta(days=7):
        return "ASESOR"
    return "CERRADA"


def enviar_texto(numero, mensaje, devolver_id=False):
    """Envía un texto por Messenger. Devuelve True/False (o el message_id si devolver_id)."""
    fallo = None if devolver_id else False
    token = _token()
    if not token:
        print("MESSENGER: falta MESSENGER_PAGE_TOKEN")
        return fallo
    v = ventana(numero)
    if v == "CERRADA":
        print("MESSENGER: pasaron más de 7 días desde el último mensaje del cliente; no se puede enviar.")
        return fallo
    data = {"recipient": {"id": psid_de(numero)}, "message": {"text": mensaje[:2000]}}
    if v == "RESPUESTA":
        data["messaging_type"] = "RESPONSE"
    else:
        data["messaging_type"] = "MESSAGE_TAG"
        data["tag"] = "HUMAN_AGENT"
    try:
        r = requests.post(f"{GRAPH}/me/messages", params={"access_token": token}, json=data, timeout=30)
        print("MESSENGER STATUS:", r.status_code, r.text[:300])
        if r.status_code not in (200, 201):
            return fallo
        mid = r.json().get("message_id")
        return mid if devolver_id else True
    except Exception as error:  # noqa: BLE001
        print("ERROR ENVIANDO MESSENGER:", error)
        return fallo


def nombre_del_perfil(psid):
    """Nombre de la persona en Facebook (si Meta lo permite)."""
    token = _token()
    if not token:
        return ""
    try:
        r = requests.get(f"{GRAPH}/{psid}", params={"fields": "first_name,last_name", "access_token": token},
                         timeout=10)
        if r.status_code == 200:
            d = r.json()
            return " ".join(x for x in (d.get("first_name"), d.get("last_name")) if x)
    except Exception as error:  # noqa: BLE001
        print("MESSENGER: no se pudo leer el perfil:", error)
    return ""


# ---------------------------------------------------------------------------
# Recepción
# ---------------------------------------------------------------------------

def firma_valida(cuerpo, cabecera):
    """Valida X-Hub-Signature-256 si META_APP_SECRET está configurado."""
    secreto = os.environ.get("META_APP_SECRET", "")
    if not secreto:
        return True
    if not cabecera or not cabecera.startswith("sha256="):
        return False
    esperado = hmac.new(secreto.encode(), cuerpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, cabecera.split("=", 1)[1])


def _nombre(numero, psid):
    from .models import MensajeWhatsApp

    previo = (MensajeWhatsApp.objects.filter(numero=numero).exclude(nombre__isnull=True).exclude(nombre="")
              .values_list("nombre", flat=True).first())
    return previo or nombre_del_perfil(psid)


def _guardar_adjuntos(numero, nombre, mid, adjuntos):
    """Imágenes y archivos que manda el cliente: se guardan para verlos en la bandeja."""
    from django.core.files.base import ContentFile

    from .models import MensajeWhatsApp

    for i, a in enumerate(adjuntos or []):
        url = (a.get("payload") or {}).get("url")
        tipo = a.get("type", "file")
        m = MensajeWhatsApp(numero=numero, nombre=nombre, tipo="ENTRANTE",
                            mensaje=f"[{ 'Imagen' if tipo == 'image' else 'Archivo' } de Facebook]",
                            wa_message_id=f"{mid}#{i}" if mid else None)
        if url:
            try:
                r = requests.get(url, timeout=20)
                if r.status_code == 200:
                    ext = ".jpg" if tipo == "image" else ".bin"
                    m.archivo.save(f"messenger_{(mid or 'x')[-12:]}_{i}{ext}", ContentFile(r.content), save=False)
            except Exception as error:  # noqa: BLE001
                print("MESSENGER: no se pudo descargar el adjunto:", error)
        m.save()


def procesar_evento(ev, responder):
    """
    Un evento de entry[].messaging[]. 'responder' es responder_mensaje(numero, texto).
    """
    from .models import ConversacionWhatsApp, MensajeWhatsApp

    mensaje = ev.get("message") or {}
    postback = ev.get("postback") or {}

    # Eco: lo que envía la página (el sistema o un asesor desde Meta Business Suite)
    if mensaje.get("is_echo"):
        psid = (ev.get("recipient") or {}).get("id")
        if not psid:
            return
        numero = numero_de(psid)
        app_id = str(mensaje.get("app_id") or "")
        if app_id and app_id == os.environ.get("META_APP_ID", ""):
            return  # lo envió este sistema: ya está guardado
        texto = mensaje.get("text") or "[Adjunto]"
        hace = timezone.now() - timedelta(minutes=3)
        if MensajeWhatsApp.objects.filter(numero=numero, tipo="SALIENTE", mensaje=texto, creado__gte=hace).exists():
            return
        MensajeWhatsApp.objects.create(numero=numero, tipo="SALIENTE", mensaje=texto,
                                       wa_message_id=mensaje.get("mid"))
        # Un asesor respondió desde Facebook: el bot se calla en esta conversación
        conv, _ = ConversacionWhatsApp.objects.get_or_create(numero=numero)
        if conv.modo != "HUMANO":
            conv.modo = "HUMANO"
            conv.estado = "ASESOR"
            conv.save()
        return

    psid = (ev.get("sender") or {}).get("id")
    if not psid or not (mensaje or postback):
        return  # lecturas, entregas, reacciones…
    numero = numero_de(psid)
    mid = mensaje.get("mid")
    if mid and MensajeWhatsApp.objects.filter(wa_message_id=mid, tipo="ENTRANTE").exists():
        return  # Meta reintentó el mismo aviso
    ConversacionWhatsApp.objects.get_or_create(numero=numero, defaults={"modo": "BOT", "estado": "INICIO"})
    nombre = _nombre(numero, psid)

    if postback:
        texto = postback.get("title") or postback.get("payload") or "Hola"
        MensajeWhatsApp.objects.create(numero=numero, nombre=nombre, tipo="ENTRANTE", mensaje=texto)
        responder(numero, "hola" if postback.get("payload") in ("GET_STARTED", "EMPEZAR") else texto)
        return

    texto = (mensaje.get("text") or "").strip()
    if mensaje.get("attachments"):
        _guardar_adjuntos(numero, nombre, mid, mensaje["attachments"])
    if texto:
        MensajeWhatsApp.objects.create(numero=numero, nombre=nombre, tipo="ENTRANTE", mensaje=texto,
                                       wa_message_id=mid)
        responder(numero, texto)


def procesar_webhook(cuerpo, responder):
    data = json.loads(cuerpo.decode("utf-8"))
    if data.get("object") != "page":
        return 0
    n = 0
    for entry in data.get("entry", []):
        for ev in entry.get("messaging", []):
            try:
                procesar_evento(ev, responder)
                n += 1
            except Exception as error:  # noqa: BLE001
                import traceback

                print("ERROR PROCESANDO MESSENGER:", error)
                traceback.print_exc()
    return n
