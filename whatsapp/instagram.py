"""
Mensajes directos de Instagram en el mismo chatbot (19/12/2026).

Los mensajes que llegan al Instagram de Óptica IC entran por la MISMA dirección
que Messenger (/webhook/facebook/) y pasan por el MISMO bot que WhatsApp
(responder_mensaje). La conversación se guarda con numero = "ig:<IGSID>"
(el id que Instagram da a cada persona para esta cuenta), así que aparece en
la misma bandeja, como "Instagram".

Funciona con las dos formas que ofrece Meta para conectar Instagram:

  A) Instagram con la página de Facebook (recomendada, la misma app de Messenger)
     - Usa el mismo MESSENGER_PAGE_TOKEN y el mismo META_APP_SECRET.
     - No hace falta ninguna variable nueva.

  B) "API de Instagram con inicio de sesión de Instagram"
     - INSTAGRAM_TOKEN       token de la cuenta de Instagram (empieza con IG...)
     - INSTAGRAM_APP_SECRET  clave secreta de la app de Instagram (si es distinta
                             de META_APP_SECRET)

Variables opcionales en Heroku (Settings > Config Vars):
  INSTAGRAM_TOKEN, INSTAGRAM_APP_SECRET   (solo para la forma B)

Reglas de Meta (iguales a Messenger):
  - El bot responde dentro de las 24 h desde el último mensaje del cliente.
  - Un asesor puede responder hasta 7 días después con la etiqueta HUMAN_AGENT
    (requiere que Meta apruebe esa función).
  - Pasados los 7 días no se puede escribir: el cliente tiene que escribir primero.
  - Mientras la app no pase la revisión de Meta, solo llegan los mensajes de las
    personas que tienen un rol en la app (administradores y evaluadores).
"""
import hashlib
import hmac
import json
import os
from datetime import timedelta

import requests
from django.utils import timezone

GRAPH_FACEBOOK = "https://graph.facebook.com/v20.0"
GRAPH_INSTAGRAM = "https://graph.instagram.com/v21.0"
PREFIJO = "ig:"
LIMITE_TEXTO = 1000  # Instagram acepta hasta 1000 caracteres por mensaje


def es_instagram(numero):
    return str(numero or "").startswith(PREFIJO)


def igsid_de(numero):
    numero = str(numero)
    return numero[len(PREFIJO):] if numero.startswith(PREFIJO) else numero


def numero_de(igsid):
    return f"{PREFIJO}{igsid}"


def _token_y_base():
    """Token y dirección de envío según la forma de conexión (A o B)."""
    propio = os.environ.get("INSTAGRAM_TOKEN", "").strip()
    if propio:
        if propio.startswith("IG"):
            return propio, GRAPH_INSTAGRAM
        return propio, GRAPH_FACEBOOK
    return os.environ.get("MESSENGER_PAGE_TOKEN", "").strip(), GRAPH_FACEBOOK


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
    """Envía un texto por Instagram. Devuelve True/False (o el message_id si devolver_id)."""
    fallo = None if devolver_id else False
    token, base = _token_y_base()
    if not token:
        print("INSTAGRAM: falta MESSENGER_PAGE_TOKEN (o INSTAGRAM_TOKEN)")
        return fallo
    v = ventana(numero)
    if v == "CERRADA":
        print("INSTAGRAM: pasaron más de 7 días desde el último mensaje del cliente; no se puede enviar.")
        return fallo
    data = {"recipient": {"id": igsid_de(numero)}, "message": {"text": (mensaje or "")[:LIMITE_TEXTO]}}
    if v == "RESPUESTA":
        data["messaging_type"] = "RESPONSE"
    else:
        data["messaging_type"] = "MESSAGE_TAG"
        data["tag"] = "HUMAN_AGENT"
    try:
        r = requests.post(f"{base}/me/messages", params={"access_token": token}, json=data, timeout=30)
        print("INSTAGRAM STATUS:", r.status_code, r.text[:300])
        if r.status_code not in (200, 201):
            return fallo
        mid = r.json().get("message_id")
        return mid if devolver_id else True
    except Exception as error:  # noqa: BLE001
        print("ERROR ENVIANDO INSTAGRAM:", error)
        return fallo


def nombre_del_perfil(igsid):
    """Nombre o usuario de la persona en Instagram (si Meta lo permite)."""
    token, base = _token_y_base()
    if not token:
        return ""
    try:
        r = requests.get(f"{base}/{igsid}", params={"fields": "name,username", "access_token": token},
                         timeout=10)
        if r.status_code == 200:
            d = r.json()
            nombre = (d.get("name") or "").strip()
            usuario = (d.get("username") or "").strip()
            if nombre and usuario:
                return f"{nombre} (@{usuario})"
            return nombre or (f"@{usuario}" if usuario else "")
    except Exception as error:  # noqa: BLE001
        print("INSTAGRAM: no se pudo leer el perfil:", error)
    return ""


# ---------------------------------------------------------------------------
# Recepción
# ---------------------------------------------------------------------------

def es_webhook_instagram(cuerpo):
    try:
        return json.loads(cuerpo.decode("utf-8")).get("object") == "instagram"
    except Exception:  # noqa: BLE001
        return False


def firma_valida(cuerpo, cabecera):
    """
    Valida X-Hub-Signature-256 con META_APP_SECRET o INSTAGRAM_APP_SECRET.
    Si no hay ninguna clave configurada, acepta (igual que Messenger).
    """
    secretos = [s for s in (os.environ.get("META_APP_SECRET", ""),
                            os.environ.get("INSTAGRAM_APP_SECRET", "")) if s]
    if not secretos:
        return True
    if not cabecera or not cabecera.startswith("sha256="):
        return False
    recibido = cabecera.split("=", 1)[1]
    for secreto in secretos:
        esperado = hmac.new(secreto.encode(), cuerpo, hashlib.sha256).hexdigest()
        if hmac.compare_digest(esperado, recibido):
            return True
    return False


def _nombre(numero, igsid):
    from .models import MensajeWhatsApp

    previo = (MensajeWhatsApp.objects.filter(numero=numero).exclude(nombre__isnull=True).exclude(nombre="")
              .values_list("nombre", flat=True).first())
    return previo or nombre_del_perfil(igsid)


def _guardar_adjuntos(numero, nombre, mid, adjuntos):
    """Fotos, audios y videos que manda el cliente: se guardan para verlos en la bandeja."""
    from django.core.files.base import ContentFile

    from .models import MensajeWhatsApp

    etiquetas = {"image": "Imagen", "video": "Video", "audio": "Audio", "share": "Publicación compartida",
                 "story_mention": "Mención en historia", "ig_reel": "Reel compartido", "reel": "Reel compartido"}
    extensiones = {"image": ".jpg", "video": ".mp4", "audio": ".mp4"}
    for i, a in enumerate(adjuntos or []):
        tipo = a.get("type", "file")
        url = (a.get("payload") or {}).get("url")
        m = MensajeWhatsApp(numero=numero, nombre=nombre, tipo="ENTRANTE",
                            mensaje=f"[{etiquetas.get(tipo, 'Archivo')} de Instagram]",
                            wa_message_id=f"{mid}#{i}" if mid else None)
        if url and tipo in extensiones:
            try:
                r = requests.get(url, timeout=20)
                if r.status_code == 200:
                    m.archivo.save(f"instagram_{(mid or 'x')[-12:]}_{i}{extensiones[tipo]}",
                                   ContentFile(r.content), save=False)
            except Exception as error:  # noqa: BLE001
                print("INSTAGRAM: no se pudo descargar el adjunto:", error)
        elif url:
            m.mensaje = f"{m.mensaje} {url}"
        m.save()


def _cuentas_propias(entry):
    """Ids de la cuenta de Instagram de la óptica (para reconocer los ecos)."""
    ids = {str(entry.get("id") or "")}
    propia = os.environ.get("INSTAGRAM_ACCOUNT_ID", "")
    if propia:
        ids.add(propia)
    ids.discard("")
    return ids


def procesar_evento(ev, responder, cuentas_propias=()):
    """
    Un evento de entry[].messaging[]. 'responder' es responder_mensaje(numero, texto).
    """
    from .models import ConversacionWhatsApp, MensajeWhatsApp

    mensaje = ev.get("message") or {}
    postback = ev.get("postback") or {}
    emisor = str((ev.get("sender") or {}).get("id") or "")

    if mensaje.get("is_deleted") or mensaje.get("is_unsupported"):
        return

    # Eco: lo que envía la cuenta (el sistema, o un asesor desde Instagram o Business Suite)
    if mensaje.get("is_echo") or (emisor and emisor in cuentas_propias):
        igsid = (ev.get("recipient") or {}).get("id")
        if not igsid:
            return
        numero = numero_de(igsid)
        mid = mensaje.get("mid")
        if mid and MensajeWhatsApp.objects.filter(wa_message_id=mid).exists():
            return  # lo envió este sistema: ya está guardado
        texto = mensaje.get("text") or "[Adjunto]"
        hace = timezone.now() - timedelta(minutes=3)
        if MensajeWhatsApp.objects.filter(numero=numero, tipo="SALIENTE", mensaje=texto[:LIMITE_TEXTO],
                                          creado__gte=hace).exists():
            return
        if MensajeWhatsApp.objects.filter(numero=numero, tipo="SALIENTE", mensaje=texto,
                                          creado__gte=hace).exists():
            return
        MensajeWhatsApp.objects.create(numero=numero, tipo="SALIENTE", mensaje=texto, wa_message_id=mid)
        # Un asesor respondió desde Instagram: el bot se calla en esta conversación
        conv, _ = ConversacionWhatsApp.objects.get_or_create(numero=numero)
        if conv.modo != "HUMANO":
            conv.modo = "HUMANO"
            conv.estado = "ASESOR"
            conv.save()
        return

    if not emisor or not (mensaje or postback):
        return  # lecturas, reacciones, referidos...
    numero = numero_de(emisor)
    mid = mensaje.get("mid") or postback.get("mid")
    if mid and MensajeWhatsApp.objects.filter(wa_message_id=mid, tipo="ENTRANTE").exists():
        return  # Meta reintentó el mismo aviso
    ConversacionWhatsApp.objects.get_or_create(numero=numero, defaults={"modo": "BOT", "estado": "INICIO"})
    nombre = _nombre(numero, emisor)

    if postback:
        texto = postback.get("title") or postback.get("payload") or "Hola"
        MensajeWhatsApp.objects.create(numero=numero, nombre=nombre, tipo="ENTRANTE", mensaje=texto,
                                       wa_message_id=mid)
        responder(numero, "hola" if postback.get("payload") in ("GET_STARTED", "EMPEZAR") else texto)
        return

    texto = (mensaje.get("text") or "").strip()
    # Respuesta a una historia o a un anuncio: se deja la referencia en la bandeja
    respuesta_a = mensaje.get("reply_to") or {}
    historia = (respuesta_a.get("story") or {}).get("url")
    if historia and texto:
        texto_guardado = f"{texto}\n(Respondió a tu historia: {historia})"
    else:
        texto_guardado = texto

    if mensaje.get("attachments"):
        _guardar_adjuntos(numero, nombre, mid, mensaje["attachments"])
    if texto:
        MensajeWhatsApp.objects.create(numero=numero, nombre=nombre, tipo="ENTRANTE", mensaje=texto_guardado,
                                       wa_message_id=mid)
        responder(numero, texto)


def procesar_webhook(cuerpo, responder):
    data = json.loads(cuerpo.decode("utf-8"))
    if data.get("object") != "instagram":
        return 0
    n = 0
    for entry in data.get("entry", []):
        propias = _cuentas_propias(entry)
        for ev in entry.get("messaging", []):
            try:
                procesar_evento(ev, responder, propias)
                n += 1
            except Exception as error:  # noqa: BLE001
                import traceback

                print("ERROR PROCESANDO INSTAGRAM:", error)
                traceback.print_exc()
    return n


def atender_webhook(request, responder):
    """Lo llama /webhook/facebook/ cuando el aviso es de Instagram. Siempre responde 200 si la firma es válida."""
    from django.http import HttpResponse

    if not firma_valida(request.body, request.headers.get("X-Hub-Signature-256", "")):
        print("INSTAGRAM: firma inválida, se ignora")
        return HttpResponse(status=403)
    try:
        n = procesar_webhook(request.body, responder)
        print("WEBHOOK INSTAGRAM: eventos procesados", n)
    except Exception as error:  # noqa: BLE001
        import traceback

        print("ERROR WEBHOOK INSTAGRAM:", error)
        traceback.print_exc()
    # Siempre 200: si no, Meta reintenta y al final desactiva el webhook.
    return HttpResponse("EVENT_RECEIVED", status=200)
