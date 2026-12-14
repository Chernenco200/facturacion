"""
Facebook Messenger en el mismo bot (13/12/2026).

    python manage.py test whatsapp.test_messenger
"""
import hashlib
import hmac
import json
import os
from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.test import TestCase, override_settings
from django.utils import timezone

from whatsapp import messenger
from whatsapp.models import ConversacionWhatsApp, MensajeWhatsApp
from whatsapp.privacidad import numero_para_usuario
from whatsapp.tests import AJUSTES_PRUEBA

PSID = "24851234567890123"
NUM = "fb:" + PSID
URL = "/webhook/facebook/"


def evento(texto=None, eco=False, app_id=None, mid="m_1"):
    m = {"mid": mid, "text": texto}
    if eco:
        m["is_echo"] = True
        if app_id:
            m["app_id"] = app_id
        ev = {"sender": {"id": "PAGINA"}, "recipient": {"id": PSID}, "message": m}
    else:
        ev = {"sender": {"id": PSID}, "recipient": {"id": "PAGINA"}, "message": m}
    return {"object": "page", "entry": [{"id": "PAGINA", "messaging": [ev]}]}


def respuesta_ok(mid="m_out"):
    r = MagicMock(status_code=200, text="{}")
    r.json.return_value = {"message_id": mid}
    return r


@override_settings(**AJUSTES_PRUEBA)
@patch.dict(os.environ, {"MESSENGER_PAGE_TOKEN": "x", "META_APP_SECRET": "", "META_APP_ID": "999"})
@patch("whatsapp.views.avisar_asesor", return_value=True)
@patch("whatsapp.messenger.requests.get", return_value=MagicMock(status_code=200, json=lambda: {"first_name": "Rosa", "last_name": "Diaz"}))
class MessengerTests(TestCase):
    def post(self, data, firma=None):
        cuerpo = json.dumps(data).encode()
        extra = {"HTTP_X_HUB_SIGNATURE_256": firma} if firma else {}
        return self.client.post(URL, cuerpo, content_type="application/json", secure=True, **extra)

    def test_verificacion(self, *_):
        r = self.client.get(URL, {"hub.mode": "subscribe", "hub.verify_token": "optica_ic_facebook_2026",
                                  "hub.challenge": "123"}, secure=True)
        self.assertEqual(r.content, b"123")

    @patch("whatsapp.messenger.requests.post", return_value=respuesta_ok())
    def test_mensaje_pasa_por_el_bot(self, post, *_):
        r = self.post(evento("¿Hoy atienden?"))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(ConversacionWhatsApp.objects.filter(numero=NUM).exists())
        entrante = MensajeWhatsApp.objects.get(numero=NUM, tipo="ENTRANTE")
        self.assertEqual(entrante.nombre, "Rosa Diaz")
        enviado = post.call_args.kwargs["json"]
        self.assertEqual(enviado["recipient"]["id"], PSID)
        self.assertEqual(enviado["messaging_type"], "RESPONSE")
        self.assertIn("horario", enviado["message"]["text"].lower())
        self.assertTrue(MensajeWhatsApp.objects.filter(numero=NUM, tipo="SALIENTE").exists())
        # Meta reintenta el mismo aviso: no se responde dos veces
        self.post(evento("¿Hoy atienden?"))
        self.assertEqual(post.call_count, 1)

    def test_asesor_desde_facebook_calla_al_bot(self, *_):
        ConversacionWhatsApp.objects.create(numero=NUM)
        self.post(evento("Le confirmo a las 5 pm", eco=True, app_id="263902037430900", mid="m_eco"))
        c = ConversacionWhatsApp.objects.get(numero=NUM)
        self.assertEqual(c.modo, "HUMANO")
        self.assertTrue(MensajeWhatsApp.objects.filter(numero=NUM, tipo="SALIENTE", mensaje__contains="5 pm").exists())
        # eco de lo que envió el propio sistema: se ignora
        self.post(evento("Hola", eco=True, app_id="999", mid="m_eco2"))
        self.assertFalse(MensajeWhatsApp.objects.filter(mensaje="Hola").exists())

    def test_firma(self, *_):
        datos = evento("hola")
        cuerpo = json.dumps(datos).encode()
        with patch.dict(os.environ, {"META_APP_SECRET": "secreto"}):
            self.assertEqual(self.post(datos, firma="sha256=malo").status_code, 403)
            buena = "sha256=" + hmac.new(b"secreto", cuerpo, hashlib.sha256).hexdigest()
            with patch("whatsapp.messenger.requests.post", return_value=respuesta_ok()):
                self.assertEqual(self.post(datos, firma=buena).status_code, 200)

    @patch("whatsapp.messenger.requests.post", return_value=respuesta_ok())
    def test_ventanas_de_24_horas_y_7_dias(self, post, *_):
        m = MensajeWhatsApp.objects.create(numero=NUM, tipo="ENTRANTE", mensaje="hola")
        MensajeWhatsApp.objects.filter(pk=m.pk).update(creado=timezone.now() - timedelta(days=2))
        self.assertTrue(messenger.enviar_texto(NUM, "Sus lentes están listos"))
        self.assertEqual(post.call_args.kwargs["json"]["tag"], "HUMAN_AGENT")
        MensajeWhatsApp.objects.filter(pk=m.pk).update(creado=timezone.now() - timedelta(days=8))
        self.assertFalse(messenger.enviar_texto(NUM, "Hola"))
        self.assertEqual(post.call_count, 1)

    def test_en_la_bandeja(self, *_):
        self.assertEqual(numero_para_usuario(NUM, None), "Facebook Messenger")
