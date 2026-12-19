"""
Pruebas de los mensajes de Instagram (19/12/2026).

    python manage.py test whatsapp.test_instagram

No se conectan a Meta: las llamadas a internet están simuladas.
"""
import hashlib
import hmac
import json
import os
from datetime import timedelta
from unittest import mock

from django.test import TestCase
from django.utils import timezone

from whatsapp import instagram
from whatsapp.models import ConversacionWhatsApp, MensajeWhatsApp

URL = "/webhook/facebook/"
SECRETO = "secreto-de-prueba"
CUENTA = "17841400000000001"   # cuenta de Instagram de la óptica (ficticia)
CLIENTE = "990000000000001"     # IGSID de un cliente (ficticio)


def _cuerpo(eventos, objeto="instagram"):
    return json.dumps({"object": objeto, "entry": [{"id": CUENTA, "time": 1, "messaging": eventos}]}).encode()


def _firma(cuerpo, secreto=SECRETO):
    return "sha256=" + hmac.new(secreto.encode(), cuerpo, hashlib.sha256).hexdigest()


def _respuesta(status=200, datos=None):
    r = mock.Mock()
    r.status_code = status
    r.text = json.dumps(datos or {})
    r.json.return_value = datos or {}
    return r


ENTORNO = {"META_APP_SECRET": SECRETO, "MESSENGER_PAGE_TOKEN": "EAA-token-de-prueba",
           "INSTAGRAM_TOKEN": "", "INSTAGRAM_APP_SECRET": ""}


@mock.patch.dict(os.environ, ENTORNO)
class WebhookInstagramTests(TestCase):

    def _post(self, cuerpo, firma=None):
        return self.client.post(URL, data=cuerpo, content_type="application/json", secure=True,
                                HTTP_X_HUB_SIGNATURE_256=firma if firma is not None else _firma(cuerpo))

    @mock.patch("whatsapp.instagram.requests.get", return_value=_respuesta(200, {"name": "Ana Prueba", "username": "anaprueba"}))
    @mock.patch("whatsapp.instagram.requests.post", return_value=_respuesta(200, {"message_id": "m_salida_1"}))
    def test_mensaje_entrante_llega_a_la_bandeja_y_el_bot_responde(self, post, _get):
        cuerpo = _cuerpo([{"sender": {"id": CLIENTE}, "recipient": {"id": CUENTA}, "timestamp": 1,
                           "message": {"mid": "m_entrada_1", "text": "hola"}}])
        r = self._post(cuerpo)
        self.assertEqual(r.status_code, 200)

        numero = f"ig:{CLIENTE}"
        self.assertTrue(ConversacionWhatsApp.objects.filter(numero=numero).exists())
        entrante = MensajeWhatsApp.objects.get(numero=numero, tipo="ENTRANTE")
        self.assertEqual(entrante.mensaje, "hola")
        self.assertEqual(entrante.wa_message_id, "m_entrada_1")
        self.assertEqual(entrante.nombre, "Ana Prueba (@anaprueba)")

        # El bot contestó por Instagram, al mismo cliente, con el token de la página
        self.assertTrue(post.called)
        url = post.call_args.args[0]
        self.assertIn("graph.facebook.com", url)
        self.assertTrue(url.endswith("/me/messages"))
        enviado = post.call_args.kwargs["json"]
        self.assertEqual(enviado["recipient"]["id"], CLIENTE)
        self.assertEqual(enviado["messaging_type"], "RESPONSE")
        self.assertLessEqual(len(enviado["message"]["text"]), 1000)

    @mock.patch("whatsapp.instagram.requests.get", return_value=_respuesta(404))
    @mock.patch("whatsapp.instagram.requests.post", return_value=_respuesta(200, {"message_id": "m_salida"}))
    def test_aviso_repetido_no_se_duplica(self, post, _get):
        cuerpo = _cuerpo([{"sender": {"id": CLIENTE}, "recipient": {"id": CUENTA},
                           "message": {"mid": "m_repetido", "text": "hola"}}])
        self._post(cuerpo)
        llamadas = post.call_count
        self._post(cuerpo)
        self.assertEqual(MensajeWhatsApp.objects.filter(wa_message_id="m_repetido", tipo="ENTRANTE").count(), 1)
        self.assertEqual(post.call_count, llamadas)

    @mock.patch("whatsapp.instagram.requests.post")
    def test_firma_invalida_se_rechaza(self, post):
        cuerpo = _cuerpo([{"sender": {"id": CLIENTE}, "message": {"mid": "m_x", "text": "hola"}}])
        r = self._post(cuerpo, firma="sha256=" + "0" * 64)
        self.assertEqual(r.status_code, 403)
        self.assertFalse(MensajeWhatsApp.objects.exists())
        post.assert_not_called()

    @mock.patch("whatsapp.instagram.requests.post")
    def test_eco_de_un_asesor_pasa_la_conversacion_a_humano(self, post):
        numero = f"ig:{CLIENTE}"
        ConversacionWhatsApp.objects.create(numero=numero, modo="BOT", estado="INICIO")
        cuerpo = _cuerpo([{"sender": {"id": CUENTA}, "recipient": {"id": CLIENTE},
                           "message": {"mid": "m_eco_1", "text": "Hola, te escribe Ana de Óptica IC", "is_echo": True}}])
        r = self._post(cuerpo)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(MensajeWhatsApp.objects.filter(numero=numero, tipo="SALIENTE", wa_message_id="m_eco_1").exists())
        conv = ConversacionWhatsApp.objects.get(numero=numero)
        self.assertEqual(conv.modo, "HUMANO")
        post.assert_not_called()

    def test_eco_de_lo_que_envio_el_sistema_no_se_guarda_dos_veces(self):
        numero = f"ig:{CLIENTE}"
        MensajeWhatsApp.objects.create(numero=numero, tipo="SALIENTE", mensaje="Menú", wa_message_id="m_sis_1")
        cuerpo = _cuerpo([{"sender": {"id": CUENTA}, "recipient": {"id": CLIENTE},
                           "message": {"mid": "m_sis_1", "text": "Menú", "is_echo": True}}])
        self._post(cuerpo)
        self.assertEqual(MensajeWhatsApp.objects.filter(numero=numero, tipo="SALIENTE").count(), 1)

    @mock.patch("whatsapp.instagram.requests.get", return_value=_respuesta(200))
    @mock.patch("whatsapp.instagram.requests.post", return_value=_respuesta(200, {"message_id": "m"}))
    def test_foto_del_cliente_se_guarda(self, _post, get):
        # La prueba guarda la foto en una carpeta temporal de tu PC, no en el
        # almacenamiento de producción (que en tu equipo puede no tener claves).
        import shutil
        import tempfile

        from django.core.files.storage import FileSystemStorage

        carpeta = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, carpeta, True)
        campo = MensajeWhatsApp._meta.get_field("archivo")
        parche = mock.patch.object(campo, "storage", FileSystemStorage(location=carpeta))
        parche.start()
        self.addCleanup(parche.stop)

        get.return_value.content = b"\xff\xd8foto"
        cuerpo = _cuerpo([{"sender": {"id": CLIENTE}, "recipient": {"id": CUENTA},
                           "message": {"mid": "m_foto", "attachments": [
                               {"type": "image", "payload": {"url": "https://cdn.ejemplo/foto.jpg"}}]}}])
        self._post(cuerpo)
        foto = MensajeWhatsApp.objects.get(numero=f"ig:{CLIENTE}", tipo="ENTRANTE")
        self.assertIn("Imagen de Instagram", foto.mensaje)
        self.assertTrue(foto.archivo, "La foto no se guardó: revisa la línea 'INSTAGRAM: no se pudo descargar el adjunto' más arriba")

    @mock.patch("whatsapp.instagram.requests.post")
    def test_lecturas_y_reacciones_se_ignoran(self, post):
        cuerpo = _cuerpo([{"sender": {"id": CLIENTE}, "recipient": {"id": CUENTA}, "read": {"mid": "m1"}},
                          {"sender": {"id": CLIENTE}, "recipient": {"id": CUENTA},
                           "reaction": {"mid": "m1", "action": "react", "emoji": "❤"}}])
        r = self._post(cuerpo)
        self.assertEqual(r.status_code, 200)
        self.assertFalse(MensajeWhatsApp.objects.exists())
        post.assert_not_called()


@mock.patch.dict(os.environ, ENTORNO)
class EnvioInstagramTests(TestCase):

    def _entrante(self, hace):
        m = MensajeWhatsApp.objects.create(numero=f"ig:{CLIENTE}", tipo="ENTRANTE", mensaje="hola")
        MensajeWhatsApp.objects.filter(pk=m.pk).update(creado=timezone.now() - hace)

    @mock.patch("whatsapp.instagram.requests.post", return_value=_respuesta(200, {"message_id": "m1"}))
    def test_utils_envia_por_instagram(self, post):
        from whatsapp.utils import enviar_whatsapp_texto, normalizar_numero

        self._entrante(timedelta(minutes=5))
        self.assertEqual(normalizar_numero(f"ig:{CLIENTE}"), f"ig:{CLIENTE}")
        self.assertEqual(enviar_whatsapp_texto(f"ig:{CLIENTE}", "Hola", devolver_id=True), "m1")
        self.assertEqual(post.call_args.kwargs["json"]["recipient"]["id"], CLIENTE)

    @mock.patch("whatsapp.instagram.requests.post", return_value=_respuesta(200, {"message_id": "m2"}))
    def test_asesor_entre_24_horas_y_7_dias_usa_human_agent(self, post):
        self._entrante(timedelta(days=2))
        self.assertTrue(instagram.enviar_texto(f"ig:{CLIENTE}", "Hola"))
        self.assertEqual(post.call_args.kwargs["json"]["tag"], "HUMAN_AGENT")

    @mock.patch("whatsapp.instagram.requests.post")
    def test_pasados_7_dias_no_se_envia(self, post):
        self._entrante(timedelta(days=8))
        self.assertFalse(instagram.enviar_texto(f"ig:{CLIENTE}", "Hola"))
        post.assert_not_called()

    @mock.patch.dict(os.environ, {"INSTAGRAM_TOKEN": "IGAA-token-de-prueba"})
    @mock.patch("whatsapp.instagram.requests.post", return_value=_respuesta(200, {"message_id": "m3"}))
    def test_token_de_instagram_usa_graph_instagram(self, post):
        self._entrante(timedelta(minutes=1))
        instagram.enviar_texto(f"ig:{CLIENTE}", "Hola")
        self.assertIn("graph.instagram.com", post.call_args.args[0])

    def test_messenger_no_se_confunde_con_instagram(self):
        self.assertFalse(instagram.es_webhook_instagram(_cuerpo([], objeto="page")))
        self.assertTrue(instagram.es_webhook_instagram(_cuerpo([])))

    def test_bandeja_muestra_instagram_en_lugar_del_id(self):
        from whatsapp import privacidad

        for nombre in dir(privacidad):
            funcion = getattr(privacidad, nombre)
            if callable(funcion) and getattr(funcion, "__module__", "") == privacidad.__name__:
                try:
                    if funcion(f"ig:{CLIENTE}", None) == "Instagram":
                        return
                except Exception:  # noqa: BLE001
                    continue
        self.fail("privacidad.py no muestra 'Instagram' para las conversaciones ig:")
