"""
Bot de WhatsApp: reglas sacadas de la revisión de conversaciones (09/12/2026).

    python manage.py test whatsapp.test_bot_reglas
"""
from datetime import datetime, timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from core.models import Cliente, OrdenTrabajo, TicketVenta
from whatsapp import reglas
from whatsapp.models import ConversacionWhatsApp, MensajeWhatsApp
from whatsapp.tests import AJUSTES_PRUEBA

NUM = "51987654321"


class ReglasTests(TestCase):
    def test_documentos(self):
        self.assertEqual(reglas.documento_identidad("48989430"), ("DNI", "48989430"))
        self.assertEqual(reglas.documento_identidad("DNI: 76779191"), ("DNI", "76779191"))
        self.assertEqual(reglas.documento_identidad("Boleta Dni 42301706"), ("DNI", "42301706"))
        self.assertEqual(reglas.documento_identidad("RUC 20394040364"), ("RUC", "20394040364"))
        self.assertEqual(reglas.documento_identidad("20607454745"), ("RUC", "20607454745"))
        self.assertEqual(reglas.documento_identidad("CE 003476778"), ("CE", "003476778"))
        self.assertIsNone(reglas.documento_identidad("002637"))
        self.assertIsNone(reglas.documento_identidad("mi pedido de 48989430 soles está listo? quisiera saber"))
        self.assertIn("****9430", reglas.respuesta_documento("DNI", "48989430"))

    def test_ticket_suelto(self):
        self.assertEqual(reglas.numero_ticket_suelto("002637"), 2637)
        self.assertEqual(reglas.numero_ticket_suelto("Ticket 2650"), 2650)
        self.assertEqual(reglas.numero_ticket_suelto("#2650"), 2650)
        self.assertIsNone(reglas.numero_ticket_suelto("000123"))
        self.assertIsNone(reglas.numero_ticket_suelto("2"))
        self.assertIsNone(reglas.numero_ticket_suelto("48989430"))

    def test_acuses_y_autorespuestas(self):
        for t in ["👍", "👍🏻", "Gracias 🫂", "ok gracias", "Si", "😊", "Muy amable"]:
            self.assertTrue(reglas.es_acuse(t), t)
        for t in ["Ya están mis lentes?", "Va a demorar", "Hola"]:
            self.assertFalse(reglas.es_acuse(t), t)
        self.assertTrue(reglas.es_autorespuesta_externa(
            "✨ ¡Bienvenido(a)! Gracias por comunicarte con nosotros. En breve responderemos tu mensaje."))
        self.assertFalse(reglas.es_autorespuesta_externa("Gracias por la atención, todo bien"))

    def test_horario(self):
        self.assertTrue(reglas.pregunta_horario("Hasta que hora es la cita señorita"))
        self.assertTrue(reglas.pregunta_horario("Hoy atienden?"))
        self.assertTrue(reglas.pregunta_horario("Disculpe a qué hora cierran?"))
        self.assertFalse(reglas.pregunta_horario("a qué hora estarán listos mis lentes"))
        lunes = timezone.make_aware(datetime(2026, 12, 14, 8, 0))
        self.assertIn("Hoy lunes atendemos de 9:00 a. m. a 7:45 p. m.; abrimos hoy", reglas.horario_hoy(lunes))

    def test_datos_de_cita(self):
        self.assertTrue(reglas.parecen_datos_de_cita("Carolina León, sábado 10.30 am, ajustar lentes."))
        self.assertFalse(reglas.parecen_datos_de_cita("Un aprox de lente deportivo así... Precio ?"))


@override_settings(**AJUSTES_PRUEBA)
class FlujoTests(TestCase):
    def setUp(self):
        self.enviados = []

        def enviar(numero, texto):
            self.enviados.append(texto)
            MensajeWhatsApp.objects.create(numero=numero, tipo="SALIENTE", mensaje=texto)

        for objetivo in ("whatsapp.views.enviar_whatsapp_texto_y_guardar",):
            p = patch(objetivo, side_effect=enviar)
            p.start()
            self.addCleanup(p.stop)
        p = patch("whatsapp.views.avisar_asesor", return_value=True)
        self.aviso = p.start()
        self.addCleanup(p.stop)
        p = patch("whatsapp.views.responder_con_openai", return_value="[ASESOR]")
        self.ia = p.start()
        self.addCleanup(p.stop)
        self.cliente = Cliente.objects.create(nombre="ANA PEREZ", telefono="987654321")

    def escribe(self, texto):
        from whatsapp.views import responder_mensaje

        MensajeWhatsApp.objects.create(numero=NUM, tipo="ENTRANTE", mensaje=texto)
        n = len(self.enviados)
        responder_mensaje(NUM, texto)
        return self.enviados[n:]

    def test_dni_tras_la_compra(self):
        MensajeWhatsApp.objects.create(numero=NUM, tipo="SALIENTE",
                                       mensaje="Hola ANA 😊\n\nGracias por tu compra en Óptica IC.")
        r = self.escribe("48989430")
        self.assertEqual(len(r), 1)
        self.assertIn("boleta electrónica", r[0])
        self.cliente.refresh_from_db()
        self.assertEqual(self.cliente.DNI, "48989430")
        self.assertTrue(self.aviso.called)
        self.ia.assert_not_called()

    def test_like_tras_la_compra_no_dice_que_todo_va_bien(self):
        MensajeWhatsApp.objects.create(numero=NUM, tipo="SALIENTE",
                                       mensaje="Hola ANA 😊\n\nGracias por tu compra en Óptica IC.")
        r = self.escribe("👍")
        self.assertIn("apenas tus lentes estén listos", r[0])
        # otro 👍 a esa cortesía: ya no se responde
        self.assertEqual(self.escribe("👍"), [])

    def test_estado_por_celular_sin_pedir_ticket(self):
        t = TicketVenta.objects.create(total=100, a_cuenta=50, saldo=50, numero=2750, cliente=self.cliente, fecha_emision=timezone.localdate(),
                                       fecha_entrega=(timezone.localdate() + timedelta(days=1)).strftime("%d/%m/%Y"),
                                       hora_entrega="5:00 p. m.")
        OrdenTrabajo.objects.create(ticket=t, estado="BISELADO")
        r = self.escribe("2")
        self.assertIn("Ticket N° 2750", r[0])
        self.assertIn("Entrega prevista", r[0])
        self.assertEqual(ConversacionWhatsApp.objects.get(numero=NUM).estado, "FINALIZADO")

    def test_entrega_vencida_pasa_a_asesor(self):
        ayer = timezone.localdate() - timedelta(days=1)
        t = TicketVenta.objects.create(total=100, a_cuenta=50, saldo=50, numero=2751, cliente=self.cliente, fecha_emision=ayer,
                                       fecha_entrega=ayer.strftime("%d/%m/%Y"), hora_entrega="2:00 p. m.")
        OrdenTrabajo.objects.create(ticket=t, estado="UV")
        r = self.escribe("002751")
        self.assertIn("disculpas por la demora", r[0])
        self.assertEqual(ConversacionWhatsApp.objects.get(numero=NUM).modo, "HUMANO")

    def test_ticket_repetido_no_entra_en_bucle(self):
        t = TicketVenta.objects.create(total=100, a_cuenta=50, saldo=50, numero=2637, fecha_emision=timezone.localdate())
        OrdenTrabajo.objects.create(ticket=t, estado="LAB_PEDIDO")
        for _ in range(3):
            r = self.escribe("002637")
            self.assertIn("Ticket N° 2637", r[0])
        self.ia.assert_not_called()

    def test_autorespuesta_de_otro_negocio(self):
        r = self.escribe("¡Hola, somos una tienda de ropa con estilo, calidad y mucha actitud! Pregunta por promociones")
        self.assertEqual(r, [])
        self.aviso.assert_not_called()

    def test_hasta_que_hora_es_la_cita(self):
        r = self.escribe("Hasta que hora es la cita señorita")
        self.assertIn("Nuestro horario de atención", r[0])
        self.assertNotEqual(ConversacionWhatsApp.objects.get(numero=NUM).estado, "ESPERANDO_DATOS_CITA")

    def test_respuesta_del_equipo_calla_al_bot(self):
        from django.contrib.auth.models import User

        conv = ConversacionWhatsApp.objects.create(numero=NUM)
        jefe = User.objects.create_superuser("jefe", password="x")
        self.client.force_login(jefe)
        with patch("whatsapp.views.enviar_whatsapp_texto", return_value="wamid.1"), \
                patch("incentivos.middleware.dentro_de_horario", return_value=True):
            self.client.post(f"/whatsapp/chat/{conv.pk}/", {"mensaje": "Sus lentes estarán en 20 minutos"})
        conv.refresh_from_db()
        self.assertEqual(conv.modo, "HUMANO")
        r = self.escribe("Seguro??")
        self.assertEqual(r[:1] and [x for x in r if "Tu pedido" in x], [])
        self.ia.assert_not_called()
