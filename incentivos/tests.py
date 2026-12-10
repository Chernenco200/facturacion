from datetime import date, datetime, time, timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase

from core.models import Producto
from incentivos import services as S
from incentivos.models import Asistencia, MovimientoPuntos, Tarea, TipoTarea, Trabajador, Turno
from incentivos.tiempo import LIMA, primer_dia


def a_las(fecha, h, m=0):
    import datetime as dt

    return mock.patch("django.utils.timezone.now",
                      lambda: datetime.combine(fecha, time(h, m)).replace(tzinfo=LIMA).astimezone(dt.timezone.utc))


class PuntosICTests(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("ana", password="x")
        self.t = Trabajador.objects.create(usuario=self.u, nombre_vendedor="Ana")
        self.lunes = date(2026, 12, 7)
        Turno.objects.create(usuario=self.u, fecha=self.lunes, hora_entrada=time(9), hora_salida=time(18))

    def test_meta_diaria(self):
        self.assertEqual(S.meta_del_dia(self.lunes, 0), Decimal("50"))
        self.assertEqual(S.meta_del_dia(self.lunes, 3), Decimal("29"))
        self.assertEqual(S.meta_del_dia(self.lunes, 10), Decimal("10"))
        self.assertEqual(S.meta_del_dia(date(2026, 12, 12), 1), Decimal("13"))  # sábado

    def test_pago(self):
        p = date(2026, 12, 1)
        self.assertEqual(S.pago(Decimal(1050), Decimal(900), p), Decimal("285.00"))  # ejemplo de la ficha
        self.assertEqual(S.pago(Decimal(800), Decimal(900), p), Decimal("200.00"))
        self.assertEqual(S.pago(Decimal(3000), Decimal(900), p), Decimal("450.00"))  # tope

    def test_tardanzas(self):
        with a_las(self.lunes, 9, 0):
            ok, _ = S.marcar(self.u, "entrada")
        self.assertTrue(ok)
        self.assertEqual(MovimientoPuntos.suma(usuario=self.u), Decimal("1"))
        martes = date(2026, 12, 8)
        Turno.objects.create(usuario=self.u, fecha=martes, hora_entrada=time(9), hora_salida=time(18))
        with a_las(martes, 9, 20):
            S.marcar(self.u, "entrada")
        a = Asistencia.objects.get(usuario=self.u, fecha=martes)
        self.assertEqual(a.minutos_tarde, 10)  # tolerancia general de 10 min que se descuenta
        self.assertEqual(MovimientoPuntos.suma(usuario=self.u, fecha=martes), Decimal("-3"))
        miercoles = date(2026, 12, 9)
        Turno.objects.create(usuario=self.u, fecha=miercoles, hora_entrada=time(9), hora_salida=time(19, 45))
        with a_las(miercoles, 9, 5):
            S.marcar(self.u, "entrada")
        self.assertEqual(MovimientoPuntos.suma(usuario=self.u, fecha=miercoles), Decimal("1"))  # 9:05 a tiempo

    def test_falta_y_justificacion(self):
        with a_las(self.lunes, 23, 0):
            S.procesar_dia(self.lunes)
        self.assertEqual(MovimientoPuntos.suma(usuario=self.u), Decimal("-10"))
        a = Asistencia.objects.get(usuario=self.u, fecha=self.lunes)
        S.justificar(a, "Descanso médico", None)
        self.assertEqual(MovimientoPuntos.suma(usuario=self.u), Decimal("0"))

    def test_reversion_al_borrar_fotos(self):
        p = Producto.objects.create(cod="T1", tipo="Monturas oftálmicas", stock=1, imagenF="a.jpg",
                                    imagenD="b.jpg", imagenL="c.jpg")
        tarea = Tarea.objects.create(tipo=TipoTarea.objects.get(codigo="FOTO"), producto=p, asignada_a=self.u,
                                     estado=Tarea.EN_CURSO)
        with a_las(self.lunes, 10):
            tarea.inicio = S.ahora()
            tarea.save()
            S.acreditar(tarea, Decimal("1"), "fotos")
        self.assertEqual(MovimientoPuntos.suma(usuario=self.u), Decimal("1"))
        p.imagenD = ""
        with self.captureOnCommitCallbacks(execute=True):
            p.save()
        self.assertEqual(Tarea.objects.get(pk=tarea.pk).estado, Tarea.ELIMINADA)
        self.assertEqual(MovimientoPuntos.suma(usuario=self.u), Decimal("0"))

    def test_una_sola_tarea_en_curso(self):
        tipo = TipoTarea.objects.get(codigo="TEL")
        Tarea.objects.create(tipo=tipo, datos={"clientes": []})
        Tarea.objects.create(tipo=tipo, datos={"clientes": []})
        with mock.patch.object(S, "generar_tareas", return_value={}):
            t1, nueva1 = S.siguiente_tarea(self.u)
            t2, nueva2 = S.siguiente_tarea(self.u)
        self.assertTrue(nueva1)
        self.assertFalse(nueva2)
        self.assertEqual(t1.pk, t2.pk)

    def test_fecha_prometida(self):
        class T:
            fecha_entrega = "16/11/2026"
            hora_entrega = "4:00 p. m."
        self.assertEqual(S.fecha_prometida(T()).hour, 16)


class BonoVentasTests(TestCase):
    def setUp(self):
        from core.models import DetalleTicketVenta, TicketVenta

        self.trabs = []
        for n in ("Ana", "Karen", "Xiomara", "Hellen"):
            u = User.objects.create_user(n.lower(), password="x")
            self.trabs.append(Trabajador.objects.create(usuario=u, nombre_vendedor=n))
        self.periodo = date(2026, 12, 1)
        num = 5000

        def ticket(vendedor, total, lineas):
            nonlocal num
            num += 1
            t = TicketVenta.objects.create(numero=num, vendedor=vendedor, fecha_emision=date(2026, 12, 5),
                                           total=Decimal(total), a_cuenta=Decimal(total), saldo=0)
            for desc, cant, precio in lineas:
                DetalleTicketVenta.objects.create(ticket_numero=t, descripcion=desc, cantidad=cant,
                                                  precio=Decimal(precio))
        # Ana: par multifocal digital fotocromático (2 líneas, una por ojo) = 3 + 2 = 5 puntos
        ticket("Ana", 30000, [("Multifocal Digital: Resina UV + AR + Fotomatic (OD)", 1, 500),
                              ("Multifocal Digital: Resina UV + AR + Fotomatic (OI)", 1, 500)])
        # Karen: par monofocal fotocromático en una línea (cantidad 2) = 2 puntos
        ticket("Karen", 26000, [("Monofocal: Resina UV + AR + Fotomatic", 2, 150)])

    def test_tramo_2_reparto(self):
        b = S.bono_ventas(self.periodo)
        self.assertEqual(b["venta"], Decimal("56000"))
        self.assertEqual(b["adicional"], Decimal("300"))  # tramo 2
        filas = {f["trabajador"].nombre_vendedor: f for f in b["filas"]}
        self.assertEqual(filas["Ana"]["puntos_venta"], Decimal("5"))
        self.assertEqual(filas["Karen"]["puntos_venta"], Decimal("2"))
        self.assertEqual(filas["Xiomara"]["total"], Decimal("250.00"))
        self.assertEqual(filas["Ana"]["adicional"] + filas["Karen"]["adicional"], Decimal("300.00"))
        self.assertEqual(b["total"], Decimal("1300.00"))

    def test_sin_puntos_va_en_partes_iguales(self):
        from core.models import DetalleTicketVenta

        DetalleTicketVenta.objects.all().delete()
        b = S.bono_ventas(self.periodo)
        self.assertTrue(all(f["adicional"] == Decimal("75.00") for f in b["filas"]))

    def test_turnos_horario_nuevo(self):
        u = self.trabs[0].usuario
        S.generar_turnos(self.periodo, {u.id: {"lunes_a_sabado": True, "descanso": 2,
                                               "domingos": [date(2026, 12, 6), date(2026, 12, 8)]}})
        self.assertFalse(Turno.objects.filter(usuario=u, fecha=date(2026, 12, 2)).exists())  # miércoles libre
        self.assertEqual(Turno.objects.get(usuario=u, fecha=date(2026, 12, 6)).hora_entrada, time(10, 30))
        self.assertEqual(Turno.objects.get(usuario=u, fecha=date(2026, 12, 7)).hora_salida, time(19, 45))
        self.assertEqual(Turno.objects.get(usuario=u, fecha=date(2026, 12, 8)).hora_entrada, time(10, 30))  # feriado
        self.assertFalse(Turno.objects.filter(usuario=u, fecha=date(2026, 12, 9)).exists())  # feriado no marcado
        self.assertFalse(Turno.objects.filter(usuario=u, fecha=date(2026, 12, 13)).exists())  # domingo no marcado


class Version2Tests(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("ana", password="x")
        self.t = Trabajador.objects.create(usuario=self.u, nombre_vendedor="Ana")

    def test_tienda_abierta_y_feriados(self):
        from incentivos.horario import tienda_abierta
        lunes = datetime(2026, 12, 7, 19, 50, tzinfo=LIMA)
        self.assertEqual(tienda_abierta(lunes), (False, "mañana martes a las 10:30 a. m."))  # 8/12 feriado
        self.assertTrue(tienda_abierta(datetime(2026, 12, 8, 11, 0, tzinfo=LIMA))[0])
        self.assertFalse(tienda_abierta(datetime(2026, 12, 8, 9, 30, tzinfo=LIMA))[0])

    def test_acceso_por_horario(self):
        from incentivos.middleware import dentro_de_horario
        self.assertTrue(dentro_de_horario(self.u, datetime(2026, 12, 7, 9, 0, tzinfo=LIMA)))
        self.assertTrue(dentro_de_horario(self.u, datetime(2026, 12, 7, 19, 55, tzinfo=LIMA)))  # margen 15 min
        self.assertFalse(dentro_de_horario(self.u, datetime(2026, 12, 7, 8, 50, tzinfo=LIMA)))
        self.assertFalse(dentro_de_horario(self.u, datetime(2026, 12, 13, 12, 0, tzinfo=LIMA)))  # domingo sin turno
        Turno.objects.create(usuario=self.u, fecha=date(2026, 12, 13), hora_entrada=time(10, 30),
                             hora_salida=time(18))
        self.assertTrue(dentro_de_horario(self.u, datetime(2026, 12, 13, 12, 0, tzinfo=LIMA)))

    def test_middleware_cierra_sesion_fuera_de_horario(self):
        from django.test import Client
        c = Client()
        c.force_login(self.u)
        with a_las(date(2026, 12, 7), 21, 0):
            # secure=True: en producción (DEBUG apagado) Django redirige primero de http a https
            r = c.get("/incentivos/", secure=True)
        self.assertEqual(r.status_code, 302)
        self.assertIn("/incentivos/marcar", r["Location"])  # fuera de horario solo se puede marcar
        with a_las(date(2026, 12, 7), 21, 0):
            self.assertEqual(c.get("/incentivos/marcar/", secure=True).status_code, 200)
            ok, msg = S.marcar(self.u, "entrada")
        self.assertTrue(ok)  # la marcación no tiene restricción de hora

    def test_limite_de_devoluciones(self):
        tipo_tel = TipoTarea.objects.get(codigo="TEL")
        for i in range(4):
            Tarea.objects.create(tipo=tipo_tel, datos={"clientes": []})
        with mock.patch.object(S, "generar_tareas", return_value={}):
            for i in range(3):
                t, _ = S.siguiente_tarea(self.u)
                ok, _ = S.soltar(t)
                self.assertTrue(ok)
                Tarea.objects.filter(pk=t.pk).update(prioridad=99)
            t, _ = S.siguiente_tarea(self.u)
            ok, msg = S.soltar(t)
        self.assertFalse(ok)
        self.assertEqual(Tarea.objects.get(pk=t.pk).estado, Tarea.EN_CURSO)

    def test_tarea_asignada_vencida_resta(self):
        t = S.asignar_tarea(self.u, "Reel de Ray-Ban", Decimal("5"), date(2026, 12, 10), None)
        with a_las(date(2026, 12, 10), 23, 0):
            S.vencer_tareas_asignadas(date(2026, 12, 10))
        self.assertEqual(Tarea.objects.get(pk=t.pk).estado, Tarea.ELIMINADA)
        self.assertEqual(MovimientoPuntos.suma(usuario=self.u), Decimal("-4"))

    def test_meta_biselador(self):
        self.assertEqual(S.meta_del_dia(date(2026, 12, 7), 1, 5), Decimal("33"))  # 50 - 7 - 2x5

    def test_lista_wa_solo_para_asignado(self):
        otro = User.objects.create_user("karen", password="x")
        Trabajador.objects.create(usuario=otro, nombre_vendedor="Karen")
        Tarea.objects.create(tipo=TipoTarea.objects.get(codigo="WA_LISTA"), fecha_objetivo=S.hoy(), asignada_a=self.u)
        self.assertTrue(S.puede_enviar_lista_wa(self.u))
        self.assertFalse(S.puede_enviar_lista_wa(otro))

    def test_venta_cerrada_por_whatsapp(self):
        from core.models import Cliente, TicketVenta
        from whatsapp.models import MensajeWhatsApp
        cli = Cliente.objects.create(nombre="Juan Pérez", telefono="987654321")
        dia = date(2026, 12, 10)
        with a_las(dia - timedelta(days=3), 11, 0):
            MensajeWhatsApp.objects.create(numero="51987654321", tipo="ENTRANTE", mensaje="¿Precio de multifocal?")
        with a_las(dia - timedelta(days=3), 11, 5):
            MensajeWhatsApp.objects.create(numero="51987654321", tipo="SALIENTE", mensaje="Desde S/ 350",
                                           enviado_por=self.u)
        TicketVenta.objects.create(numero=9001, cliente=cli, vendedor="Karen", fecha_emision=dia,
                                   total=Decimal("450"), a_cuenta=Decimal("450"), saldo=0)
        with a_las(dia, 23, 0):
            self.assertEqual(S.procesar_ventas_whatsapp(dia), 1)
            self.assertEqual(S.procesar_ventas_whatsapp(dia), 0)  # no se repite
        self.assertEqual(MovimientoPuntos.suma(usuario=self.u), Decimal("3"))

    def test_venta_whatsapp_no_cuenta_si_esperaba_pedido(self):
        from core.models import Cliente, TicketVenta
        from whatsapp.models import MensajeWhatsApp
        cli = Cliente.objects.create(nombre="Rosa", telefono="912345678")
        dia = date(2026, 12, 10)
        TicketVenta.objects.create(numero=9000, cliente=cli, vendedor="Ana", fecha_emision=dia - timedelta(days=12),
                                   total=Decimal("300"), a_cuenta=0, saldo=Decimal("300"))
        with a_las(dia - timedelta(days=2), 11, 0):
            MensajeWhatsApp.objects.create(numero="912345678", tipo="ENTRANTE", mensaje="¿Ya están mis lentes?")
        TicketVenta.objects.create(numero=9002, cliente=cli, vendedor="Ana", fecha_emision=dia,
                                   total=Decimal("200"), a_cuenta=Decimal("200"), saldo=0)
        with a_las(dia, 23, 0):
            self.assertEqual(S.procesar_ventas_whatsapp(dia), 0)


class VentaMinimaTests(TestCase):
    def test_requisito_venta_del_mes(self):
        from core.models import TicketVenta
        u = User.objects.create_user("ana", password="x")
        t = Trabajador.objects.create(usuario=u, nombre_vendedor="Ana", venta_minima_mes=Decimal("1000"))
        p = date(2026, 12, 1)
        TicketVenta.objects.create(numero=7001, vendedor="Ana", fecha_emision=date(2026, 12, 3),
                                   total=Decimal("600"), a_cuenta=Decimal("600"), saldo=0)
        r = S.requisitos(t, p, 10, 10, date(2026, 12, 31))
        self.assertFalse(r["venta_vendedor"]["ok"])
        self.assertNotIn("tickets", r)
        TicketVenta.objects.create(numero=7002, vendedor="ana", fecha_emision=date(2026, 12, 4),
                                   total=Decimal("400"), a_cuenta=Decimal("400"), saldo=0)
        self.assertTrue(S.requisitos(t, p, 10, 10, date(2026, 12, 31))["venta_vendedor"]["ok"])
        t.venta_minima_mes = None
        self.assertFalse(S.requisitos(t, p, 10, 10, date(2026, 12, 31))["venta_vendedor"]["ok"])  # general 10,000


class Cambios29NovTests(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("ana", password="x")
        self.t = Trabajador.objects.create(usuario=self.u, nombre_vendedor="Ana", tolerancia_min=20)

    def test_tolerancia_propia(self):
        dia = date(2026, 12, 7)
        Turno.objects.create(usuario=self.u, fecha=dia, hora_entrada=time(9), hora_salida=time(19, 45))
        with a_las(dia, 9, 18):
            S.marcar(self.u, "entrada")
        self.assertEqual(MovimientoPuntos.suma(usuario=self.u, fecha=dia), Decimal("1"))  # a tiempo con 20 min

    def test_inventario_una_vez_al_mes_en_dos_dias(self):
        from core.models import TomaInventario
        from incentivos.models import Alerta

        self.assertEqual(S.ventana_inventario(date(2026, 12, 15)), (date(2026, 12, 1), date(2026, 12, 2)))
        self.assertEqual(S.ventana_inventario(date(2027, 1, 20)), (date(2027, 1, 2), date(2027, 1, 3)))  # 1/1 feriado
        with a_las(date(2026, 11, 30), 10):
            S._generar_inv(date(2026, 11, 30))  # noviembre pasó sin toma
        self.assertTrue(Alerta.objects.filter(detalle="No se hizo la toma de inventario de 11/2026").exists())
        with a_las(date(2026, 12, 1), 10):
            S._generar_inv(date(2026, 12, 1))
            S._generar_inv(date(2026, 12, 1))
        self.assertEqual(Alerta.objects.filter(detalle__startswith="Abre la toma").count(), 1)
        self.assertFalse(Tarea.objects.filter(tipo__codigo="INV").exists())  # ya no hay tareas por exhibidor
        with a_las(date(2026, 12, 2), 10):
            TomaInventario.objects.create(fecha_inicio=datetime(2026, 12, 2, 10, tzinfo=LIMA))
            S._generar_inv(date(2026, 12, 3))
        self.assertFalse(Alerta.objects.filter(detalle__endswith="12/2026").exists())

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from incentivos.models import Alerta

MEMORIA = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


def foto(contenido=b"foto", nombre="m.jpg"):
    return SimpleUploadedFile(nombre, contenido, content_type="image/jpeg")


@override_settings(STORAGES=MEMORIA)
class Cambios01DicTests(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("ana", password="x")
        self.t = Trabajador.objects.create(usuario=self.u, nombre_vendedor="Ana")
        self.dia = date(2026, 12, 7)
        Turno.objects.create(usuario=self.u, fecha=self.dia, hora_entrada=time(9), hora_salida=time(19, 45))

    # 1. Hora de Lima
    def test_hora_de_lima(self):
        from django.conf import settings
        from django.utils import timezone

        from core.models import TicketVenta

        self.assertEqual(settings.TIME_ZONE, "America/Lima")
        t = TicketVenta.objects.create(numero=1, total=10, a_cuenta=10, saldo=0, vendedor="Ana")
        lima = S.ahora()
        diferencia = abs((datetime.combine(lima.date(), t.hora_emision) - lima.replace(tzinfo=None)).total_seconds())
        self.assertLess(diferencia, 120)
        self.assertEqual(timezone.localdate(), lima.date())

    # 2. Sin refrigerio
    def test_no_se_marca_refrigerio(self):
        with a_las(self.dia, 9):
            S.marcar(self.u, "entrada")
        with a_las(self.dia, 13):
            ok, msg = S.marcar(self.u, "inicio_refrigerio")
        self.assertFalse(ok)
        with a_las(self.dia, 19, 50):
            ok, _ = S.marcar(self.u, "salida")
        self.assertTrue(ok)
        a = Asistencia.objects.get(usuario=self.u, fecha=self.dia)
        self.assertIsNone(a.inicio_refrigerio)
        self.assertIsNotNone(a.salida)

    def test_pantalla_de_marcar_sin_refrigerio(self):
        from django.template.loader import get_template

        html = open(get_template("incentivos/marcar.html").origin.name, encoding="utf-8").read()
        self.assertNotIn("refrigerio", html.lower())
        self.assertIn('value="salida"', html)

    # 3. Medidores de luz
    def supervisora(self):
        self.u.profile.rol = "SUPERVISOR"
        self.u.profile.save()

    def test_medidores_una_vez_al_mes(self):
        # 09/12/2026: el día 24, para el supervisor
        self.supervisora()
        self.assertEqual(S.ventana_mensual(date(2026, 12, 20), "MED"), (date(2026, 12, 24), date(2026, 12, 25)))
        with a_las(date(2026, 12, 23), 10):
            self.assertEqual(S._generar_med(date(2026, 12, 23)), 0)
        with a_las(date(2026, 12, 24), 10):
            self.assertEqual(S._generar_med(date(2026, 12, 24)), 1)
            self.assertEqual(S._generar_med(date(2026, 12, 24)), 0)
        tarea = Tarea.objects.get(tipo__codigo="MED")
        self.assertEqual(tarea.asignada_a, self.u)
        self.assertIn("Medidor 1", tarea.descripcion)
        self.assertIn(tarea, list(S.tareas_con_responsable(self.u)))

    def test_medidores_vencidos_siguen_hasta_hacerse(self):
        self.supervisora()
        with a_las(date(2026, 12, 24), 10):
            S._generar_med(date(2026, 12, 24))
        with a_las(date(2026, 12, 28), 10):
            S._generar_med(date(2026, 12, 28))
        self.assertTrue(Tarea.objects.filter(tipo__codigo="MED", estado=Tarea.PENDIENTE).exists())
        self.assertTrue(Alerta.objects.filter(detalle__icontains="medidores").exists())
        # al devolverla a la cola sigue siendo de la supervisora
        t = Tarea.objects.get(tipo__codigo="MED")
        with a_las(date(2026, 12, 28), 11):
            S.tomar_tarea(self.u, t)
            t.refresh_from_db()
            S._devolver_a_cola(t)
        t.refresh_from_db()
        self.assertEqual(t.asignada_a, self.u)

    def test_medidores_rechazados_se_vuelven_a_pedir(self):
        self.supervisora()
        with a_las(date(2026, 12, 24), 10):
            S._generar_med(date(2026, 12, 24))
            t = Tarea.objects.get(tipo__codigo="MED")
            S.eliminar(t, None, "fotos borrosas")
            self.assertEqual(S._generar_med(date(2026, 12, 24)), 1)

    def test_medidores_salen_primero_en_la_cola(self):
        self.supervisora()
        Tarea.objects.create(tipo=TipoTarea.objects.get(codigo="TEL"), prioridad=1, datos={"clientes": []})
        with a_las(date(2026, 12, 24), 10):
            S._generar_med(date(2026, 12, 24))
            with mock.patch.object(S, "generar_tareas"):
                t, nueva = S.siguiente_tarea(self.u)
        self.assertEqual(t.tipo.codigo, "MED")

    def test_completar_medidores(self):
        self.supervisora()
        with a_las(date(2026, 12, 24), 10):
            S._generar_med(date(2026, 12, 24))
            with mock.patch.object(S, "generar_tareas"):
                tarea, _ = S.siguiente_tarea(self.u)
            ok, msg = S.completar_med(tarea, {"med_0": foto(b"a"), "med_1": foto(b"b")})
            self.assertFalse(ok)
            self.assertIn("Medidor 3", msg)
            ok, _ = S.completar_med(tarea, {"med_0": foto(b"a"), "med_1": foto(b"b"), "med_2": foto(b"c")},
                                    {"lectura_0": "1234"})
        self.assertTrue(ok)
        tarea.refresh_from_db()
        self.assertEqual(tarea.estado, Tarea.TERMINADA)  # pasa por revisión
        self.assertEqual(tarea.puntos, Decimal("3"))
        self.assertEqual(len(tarea.datos["fotos"]), 3)
        self.assertEqual(tarea.datos["fotos"][0]["lectura"], "1234")
        self.assertEqual(len(S.fotos_medidores(tarea)), 3)
        self.assertFalse(Alerta.objects.filter(tipo=Alerta.FOTO_REPETIDA).exists())
        self.assertIn(tarea, list(S.tareas_con_responsable(self.u)))  # sigue a la vista hasta aprobarla
        S.aprobar(tarea, self.u)
        self.assertNotIn(tarea, list(S.tareas_con_responsable(self.u)))

    def test_foto_de_medidor_repetida(self):
        anterior = Tarea.objects.create(tipo=TipoTarea.objects.get(codigo="MED"), estado=Tarea.APROBADA,
                                        datos={"fotos": [{"hash": S.hash_archivo(foto(b"vieja"))}]})
        tarea = Tarea.objects.create(tipo=TipoTarea.objects.get(codigo="MED"), asignada_a=self.u,
                                     estado=Tarea.EN_CURSO)
        with a_las(date(2027, 1, 4), 10):
            tarea.inicio = S.ahora()
            tarea.save()
            S.completar_med(tarea, {"med_0": foto(b"vieja"), "med_1": foto(b"b"), "med_2": foto(b"c")})
        self.assertTrue(Alerta.objects.filter(tipo=Alerta.FOTO_REPETIDA, tarea=tarea).exists())
        self.assertNotEqual(anterior.pk, tarea.pk)


@override_settings(STORAGES=MEMORIA, SECURE_SSL_REDIRECT=False)
class TurnosPorDefectoTests(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("ana", password="x")
        self.t = Trabajador.objects.create(usuario=self.u, nombre_vendedor="Ana")
        self.dic = date(2026, 12, 1)

    def turnos(self):
        return {x.fecha: x for x in Turno.objects.filter(usuario=self.u)}

    def test_horario_por_defecto_lunes_a_sabado(self):
        n = S.asegurar_turnos(self.dic, desde=date(2026, 12, 3))
        t = self.turnos()
        self.assertNotIn(date(2026, 12, 2), t)  # antes de "desde"
        self.assertNotIn(date(2026, 12, 6), t)  # domingo
        self.assertNotIn(date(2026, 12, 8), t)  # feriado
        self.assertEqual((t[date(2026, 12, 3)].hora_entrada, t[date(2026, 12, 3)].hora_salida), (time(9), time(19, 45)))
        self.assertEqual(t[date(2026, 12, 3)].minutos_refrigerio, 0)
        self.assertTrue(t[date(2026, 12, 5)].es_sabado)
        self.assertEqual(n, len(t))
        self.assertEqual(S.asegurar_turnos(self.dic, desde=date(2026, 12, 3)), 0)  # una sola vez

    def test_no_pisa_lo_programado(self):
        S.generar_turnos(self.dic, {self.u.id: {"lunes_a_sabado": True, "descanso": 2,
                                                "domingos": [date(2026, 12, 13)]}}, reemplazar=True)
        Turno.objects.filter(usuario=self.u, fecha=date(2026, 12, 21)).delete()  # ajuste manual
        S.asegurar_turnos(self.dic)
        t = self.turnos()
        self.assertNotIn(date(2026, 12, 21), t)
        self.assertNotIn(date(2026, 12, 9), t)  # descanso miércoles de la semana del domingo 13
        self.assertEqual((t[date(2026, 12, 13)].hora_entrada, t[date(2026, 12, 13)].hora_salida),
                         (time(10, 30), time(18)))

    def test_respeta_turnos_creados_antes(self):
        Turno.objects.create(usuario=self.u, fecha=date(2026, 12, 2), hora_entrada=time(9), hora_salida=time(18))
        self.assertEqual(S.asegurar_turnos(self.dic), 0)

    def test_marcar_entrada_crea_el_turno_del_dia(self):
        dia = date(2026, 12, 3)
        with a_las(dia, 9, 5):
            ok, msg = S.marcar(self.u, "entrada")
        self.assertTrue(ok)
        self.assertNotIn("No tienes turno", msg)
        self.assertTrue(Turno.objects.filter(usuario=self.u, fecha=dia).exists())

    def test_pantalla_de_turnos(self):
        from django.contrib.auth.models import Group

        jefe = User.objects.create_user("jefe", password="x", is_superuser=True)
        self.client.force_login(jefe)
        with a_las(date(2026, 12, 1), 11), \
                mock.patch("incentivos.middleware.dentro_de_horario", return_value=True):
            r = self.client.get("/incentivos/turnos/?mes=2026-12")
            self.assertEqual(r.status_code, 200)
            html = r.content.decode()
            self.assertIn("Diciembre 2026", html)
            self.assertIn("Dom 06/12", html)
            self.assertNotIn("Sun", html)
            self.assertIn("9–19:45", html)
            r = self.client.post("/incentivos/turnos/", {
                "mes": "2026-12", f"ls_{self.t.pk}": "on", f"desc_{self.t.pk}": "0",
                f"dom_{self.t.pk}_2026-12-13": "on",
            })
            self.assertEqual(r.status_code, 302)
        t = self.turnos()
        self.assertIn(date(2026, 12, 13), t)
        self.assertNotIn(date(2026, 12, 7), t)  # descanso el lunes de esa semana
        self.assertIn(date(2026, 12, 14), t)
        self.assertEqual(S.programacion_actual(self.dic, self.u.id, date(2026, 12, 1))["descanso"], 0)


class InventarioConLectoraTests(TestCase):
    """Cada montura escaneada en el módulo Inventario suma puntos a quien la escanea."""

    def setUp(self):
        from core.models import Producto, TomaInventario

        self.u = User.objects.create_user("karen", password="x")
        self.trab = Trabajador.objects.create(usuario=self.u, nombre_vendedor="Karen")
        self.otro = User.objects.create_user("visita", password="x")
        self.toma = TomaInventario.objects.create()
        self.m1 = Producto.objects.create(cod="5001", tipo="Monturas Solares", stock=1)
        self.m2 = Producto.objects.create(cod="5002", tipo="Monturas Solares", stock=2)

    def escanear(self, codigo, usuario=None):
        from core import inventario as inv

        return inv.registrar_lectura(self.toma, codigo, usuario or self.u)

    def puntos(self, usuario=None):
        return MovimientoPuntos.suma(usuario=usuario or self.u)

    def test_cada_montura_suma_puntos(self):
        lectura, _, _ = self.escanear("5001")
        self.assertEqual(lectura.puntos_ic, Decimal("0.5"))
        self.escanear("5002")
        self.escanear("5002")
        self.assertEqual(self.puntos(), Decimal("1.5"))
        tarea = Tarea.objects.get(tipo__codigo="INV", asignada_a=self.u)
        self.assertEqual(tarea.datos["monturas"], 3)
        self.assertEqual(tarea.puntos, Decimal("1.5"))
        self.assertEqual(tarea.estado, Tarea.APROBADA)

    def test_escanear_de_mas_no_suma(self):
        self.escanear("5001")
        lectura, _, _ = self.escanear("5001")  # stock 1: la segunda no suma
        self.assertEqual(lectura.puntos_ic, 0)
        self.assertEqual(self.puntos(), Decimal("0.5"))

    def test_quien_no_participa_o_codigo_inexistente_no_suma(self):
        self.escanear("5001", self.otro)
        self.escanear("9999")
        self.assertEqual(self.puntos(self.otro), 0)
        self.assertEqual(self.puntos(), 0)

    def test_deshacer_y_recontar_quitan_los_puntos(self):
        from core import inventario as inv

        self.escanear("5001")
        self.escanear("5002")
        inv.deshacer_ultima_lectura(self.toma, self.u)
        self.assertEqual(self.puntos(), Decimal("0.5"))
        inv.recontar_producto(self.toma, self.m1)
        self.assertEqual(self.puntos(), 0)
        tarea = Tarea.objects.get(tipo__codigo="INV", asignada_a=self.u)
        self.assertEqual((tarea.datos["monturas"], tarea.puntos), (0, Decimal("0")))
        self.escanear("5001")  # se vuelve a escanear: suma de nuevo
        self.assertEqual(self.puntos(), Decimal("0.5"))

    def test_panel_muestra_una_fila_por_toma(self):
        from incentivos.views import movimientos_para_panel

        for c in ("5001", "5002", "5002"):
            self.escanear(c)
        filas = movimientos_para_panel(self.u, primer_dia(S.hoy()))
        self.assertEqual(len(filas), 1)
        self.assertEqual(filas[0].puntos, Decimal("1.5"))
        self.assertIn("3 monturas", filas[0].detalle)
        info = S.inventario_del_trabajador(self.u)
        self.assertEqual((info["monturas"], info["puntos"]), (3, Decimal("1.5")))

    def test_la_api_de_escaneo_informa_los_puntos(self):
        import json

        self.u.profile.rol = "VENDEDOR"
        self.u.profile.save()
        self.client.force_login(self.u)
        with mock.patch("incentivos.middleware.dentro_de_horario", return_value=True):
            r = self.client.post(f"/inventario/{self.toma.pk}/lectura/", json.dumps({"codigo": "5001"}),
                                 content_type="application/json", secure=True)
        self.assertEqual(r.status_code, 200, r.content[:200])
        self.assertEqual(r.json()["puntos_ic"], 0.5)


class ResumenInventarioTests(InventarioConLectoraTests):
    def test_resumen_por_vitrina(self):
        from core import inventario as inv

        inv.registrar_lectura(self.toma, "5001", self.u, "Vitrina Marca")
        inv.registrar_lectura(self.toma, "5002", self.u, "Vitrina Mujer")
        inv.registrar_lectura(self.toma, "5002", self.u, "Vitrina Mujer")
        inv.registrar_lectura(self.toma, "9999", self.u, "Vitrina Mujer")  # no existe: no cuenta
        inv.registrar_lectura(self.toma, "5001", self.otro, "Vitrina Marca")  # otra persona
        r = inv.resumen_por_zona(self.toma, self.u)
        self.assertEqual([(z["zona"], z["total"]) for z in r["zonas"]], [("Vitrina Marca", 1), ("Vitrina Mujer", 2)])
        self.assertEqual((r["hoy"], r["total"]), (3, 3))
        self.assertEqual(inv.zonas_de_la_toma(self.toma), ["Vitrina Marca", "Vitrina Mujer"])

    def test_tarea_antigua_de_inventario_sin_formulario(self):
        tarea = Tarea.objects.create(tipo=TipoTarea.objects.get(codigo="INV"), exhibidor="Vitrina 2",
                                     asignada_a=self.u, estado=Tarea.EN_CURSO, inicio=S.ahora())
        self.u.profile.rol = "VENDEDOR"
        self.u.profile.save()
        self.client.force_login(self.u)
        self.escanear("5001")
        with mock.patch("incentivos.middleware.dentro_de_horario", return_value=True):
            r = self.client.get(f"/incentivos/tarea/{tarea.pk}/", secure=True)
            self.assertEqual(r.status_code, 200)
            self.assertNotContains(r, 'name="contadas"')
            self.assertContains(r, "Sin vitrina")
            r = self.client.post(f"/incentivos/tarea/{tarea.pk}/", {"accion": "terminar"}, secure=True)
        self.assertRedirects(r, "/incentivos/", fetch_redirect_response=False)
        self.assertFalse(Tarea.objects.filter(pk=tarea.pk).exists())
        self.assertEqual(self.puntos(), Decimal("0.5"))  # los puntos del escaneo se mantienen


class InventarioTiendaTests(InventarioConLectoraTests):
    def test_resumen_de_toda_la_tienda_con_quien_escaneo(self):
        from core import inventario as inv

        TomaInventario = type(self.toma)
        self.toma.estado = TomaInventario.Estado.EN_CONTEO
        self.toma.save()
        inv.registrar_lectura(self.toma, "5001", self.u, "Vitrina Marca")
        inv.registrar_lectura(self.toma, "5002", self.u, "vitrina marca")
        inv.registrar_lectura(self.toma, "5002", self.otro, "Solares")
        inv.registrar_lectura(self.toma, "5001", self.otro, "Vitrina Marca")
        r = inv.resumen_tienda(self.toma)
        self.assertEqual([(z["zona"], z["total"]) for z in r["zonas"]], [("Solares", 1), ("Vitrina Marca", 3)])
        self.assertEqual(r["zonas"][1]["escaneado_por"], "Karen (2), visita (1)")
        self.assertEqual(r["zonas"][0]["escaneado_por"], "visita")
        self.assertEqual(r["total"], 4)
        jefe = User.objects.create_superuser("jefe_inv", password="x")
        self.client.force_login(jefe)
        with mock.patch("incentivos.middleware.dentro_de_horario", return_value=True):
            resp = self.client.get("/incentivos/gerencia/", secure=True)
        self.assertContains(resp, "Inventario en curso")
        self.assertContains(resp, "Karen (2), visita (1)")
