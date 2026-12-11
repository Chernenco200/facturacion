"""
09/12/2026: horas extra, fotos elegidas por el trabajador, revisión de monturas,
limpieza de vitrinas y listas de WhatsApp solo con lunas.

    python manage.py test incentivos.test_09dic
"""
from datetime import date, time, timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import Cliente, DetalleTicketVenta, OrdenTrabajo, Producto, TicketVenta
from incentivos import services as S
from incentivos.models import Asistencia, Tarea, TipoTarea, Trabajador, Turno
from incentivos.tests import MEMORIA, a_las, foto

JUEVES = date(2026, 12, 10)
MARTES = date(2026, 12, 15)


def trabajador(nombre, rol, biselador=False):
    u = User.objects.create_user(nombre.lower(), password="x")
    u.profile.rol = rol
    u.profile.save()
    t = Trabajador.objects.create(usuario=u, nombre_vendedor=nombre, es_biselador=biselador)
    return u, t


@override_settings(STORAGES=MEMORIA, SECURE_SSL_REDIRECT=False)
class HorasExtraTests(TestCase):
    def setUp(self):
        self.u, self.t = trabajador("Ana", "SUPERVISOR")
        Turno.objects.create(usuario=self.u, fecha=JUEVES, hora_entrada=time(9), hora_salida=time(19, 45))

    def salir(self, h, m):
        with a_las(JUEVES, 9):
            S.marcar(self.u, "entrada")
        with a_las(JUEVES, h, m):
            return S.marcar(self.u, "salida")

    def test_sin_motivo_no_cuenta(self):
        ok, msg = self.salir(20, 30)
        a = Asistencia.objects.get(usuario=self.u)
        self.assertEqual(a.minutos_extra, 45)
        self.assertEqual(a.extra_estado, "")
        self.assertIn("no cuenta", msg)

    def test_venta_de_7_a_8_queda_por_aprobar(self):
        TicketVenta.objects.create(numero=2800, vendedor="Ana", fecha_emision=JUEVES, total=100, a_cuenta=100,
                                   saldo=0)
        TicketVenta.objects.filter(numero=2800).update(hora_emision=time(19, 20))
        self.salir(20, 15)
        a = Asistencia.objects.get(usuario=self.u)
        self.assertEqual((a.minutos_extra, a.extra_estado), (30, "PENDIENTE"))
        self.assertIn("ticket 2800", a.extra_motivo)

    def test_entrega_pactada_y_aprobacion_solo_admin(self):
        TicketVenta.objects.create(numero=2801, vendedor="Gisela", fecha_emision=JUEVES - timedelta(days=2),
                                   total=100, a_cuenta=50, saldo=50, fecha_entrega=JUEVES.strftime("%d/%m/%Y"),
                                   hora_entrega="7:30 p. m.")
        self.salir(20, 5)
        a = Asistencia.objects.get(usuario=self.u)
        self.assertEqual(a.extra_estado, "PENDIENTE")
        self.assertIn("Entrega pactada 19:30", a.extra_motivo)
        ok, _ = S.revisar_extra(a, self.u, True)  # supervisora: no puede
        self.assertFalse(ok)
        jefe = User.objects.create_user("jefe", password="x")
        jefe.profile.rol = "ADMIN"
        jefe.profile.save()
        ok, _ = S.revisar_extra(a, jefe, True, 15)
        self.assertTrue(ok)
        a.refresh_from_db()
        self.assertEqual((a.extra_estado, a.extra_minutos_aprobados), ("APROBADA", 15))
        r = S.resumen_extra(date(2026, 12, 1))
        self.assertEqual(r[0]["aprobados"], 15)

    def test_pantalla_de_asistencia(self):
        TicketVenta.objects.create(numero=2802, vendedor="Ana", fecha_emision=JUEVES, total=100, a_cuenta=100,
                                   saldo=0)
        TicketVenta.objects.filter(numero=2802).update(hora_emision=time(19, 5))
        self.salir(20, 0)
        jefe = User.objects.create_superuser("jefe", password="x")
        self.client.force_login(jefe)
        with mock.patch("incentivos.middleware.dentro_de_horario", return_value=True):
            r = self.client.get("/incentivos/asistencia/?mes=2026-12")
            self.assertContains(r, "por aprobar")
            a = Asistencia.objects.get(usuario=self.u)
            self.client.post("/incentivos/asistencia/?mes=2026-12", {"accion": "aprobar_extra", "id": a.pk, "minutos": 15})
        a.refresh_from_db()
        self.assertEqual(a.extra_estado, "APROBADA")


@override_settings(STORAGES=MEMORIA, SECURE_SSL_REDIRECT=False)
class FotosElegidasTests(TestCase):
    def setUp(self):
        self.u, self.t = trabajador("Gisela", "VENDEDOR")
        self.p = Producto.objects.create(cod="2000452", tipo="Monturas oftálmicas", descripcion="MONTURA VTH54",
                                         stock=1)

    def tres(self, x=b"1"):
        return {"imagenF": foto(b"F" + x), "imagenD": foto(b"D" + x), "imagenL": foto(b"L" + x)}

    def test_sube_fotos_de_la_montura_que_escoge(self):
        self.assertEqual(S.estado_fotos(self.p)["estado"], "SIN_FOTOS")
        with a_las(JUEVES, 10):
            ok, msg = S.subir_fotos(self.u, self.p, self.tres())
        self.assertTrue(ok, msg)
        t = Tarea.objects.get(tipo__codigo="FOTO")
        self.assertEqual((t.asignada_a, t.estado, t.puntos), (self.u, Tarea.TERMINADA, Decimal("3")))
        self.p.refresh_from_db()
        self.assertEqual(S.estado_fotos(self.p)["estado"], "EN_REVISION")
        with a_las(JUEVES, 11):
            ok, _ = S.subir_fotos(self.u, self.p, self.tres(b"2"))
        self.assertFalse(ok)  # ya tiene fotos nuevas

    def test_reemplaza_fotos_antiguas_con_las_tres(self):
        with a_las(date(2026, 11, 20), 10):
            S.subir_fotos(self.u, self.p, self.tres())
        self.p.refresh_from_db()
        self.assertEqual(S.estado_fotos(self.p)["estado"], "ANTIGUA")
        with a_las(JUEVES, 10):
            ok, msg = S.subir_fotos(self.u, self.p, {"imagenF": foto(b"nueva")})
            self.assertFalse(ok)
            self.assertIn("las 3", msg)
            ok, _ = S.subir_fotos(self.u, self.p, self.tres(b"nueva"))
        self.assertTrue(ok)
        self.assertEqual(Tarea.objects.filter(tipo__codigo="FOTO").count(), 2)

    def test_pantalla_y_cola(self):
        Tarea.objects.create(tipo=TipoTarea.objects.get(codigo="FOTO"), producto=self.p)
        S._generar_foto()
        self.assertFalse(Tarea.objects.filter(tipo__codigo="FOTO").exists())  # ya no hay cola de fotos
        self.client.force_login(self.u)
        with mock.patch("incentivos.middleware.dentro_de_horario", return_value=True):
            r = self.client.get(reverse("incentivos:fotos") + "?cod=2000452")
            self.assertContains(r, "MONTURA VTH54")
            r = self.client.post(reverse("incentivos:fotos"), {"cod": "2000452", **self.tres()})
        self.assertEqual(Tarea.objects.filter(tipo__codigo="FOTO", asignada_a=self.u).count(), 1)


@override_settings(STORAGES=MEMORIA, SECURE_SSL_REDIRECT=False)
class RevisionYLimpiezaTests(TestCase):
    def setUp(self):
        self.jose, _ = trabajador("Jose", "VENDEDOR", biselador=True)
        self.ana, _ = trabajador("Ana", "SUPERVISOR")
        self.gise, _ = trabajador("Gisela", "VENDEDOR")
        Producto.objects.create(cod="332201", tipo="Monturas oftálmicas", descripcion="MONTURA X", stock=1)

    def test_revision_mensual_del_biselador(self):
        with a_las(date(2026, 12, 15), 10):
            self.assertEqual(S._generar_rev(date(2026, 12, 15)), 1)
            t = Tarea.objects.get(tipo__codigo="REV")
            self.assertEqual(t.asignada_a, self.jose)
            ok, _ = S.tomar_tarea(self.jose, t)
            self.assertTrue(ok)
            t.refresh_from_db()
            ok, msg = S.completar_rev(t, [("999", "Rota", "")])
            self.assertFalse(ok)
            ok, msg = S.completar_rev(t, [])
            self.assertFalse(ok)
            ok, msg = S.completar_rev(t, [("332201", "Brazos flojos", "brazo derecho"), ("", "", "")])
        self.assertTrue(ok, msg)
        t.refresh_from_db()
        self.assertEqual(t.estado, Tarea.TERMINADA)
        self.assertEqual(t.datos["hallazgos"][0]["problema"], "Brazos flojos")
        self.assertEqual(S.hallazgos_de_monturas()[0]["cod"], "332201")

    def test_limpieza_martes_y_viernes(self):
        for u in (self.jose, self.ana, self.gise):
            Turno.objects.create(usuario=u, fecha=MARTES, hora_entrada=time(9), hora_salida=time(19, 45))
        with a_las(MARTES - timedelta(days=1), 10):
            self.assertEqual(S._generar_limp(MARTES - timedelta(days=1)), 0)  # lunes
        with a_las(MARTES, 10):
            self.assertEqual(S._generar_limp(MARTES), 3)
            self.assertEqual(S._generar_limp(MARTES), 0)
            t = Tarea.objects.get(tipo__codigo="LIMP", asignada_a=self.gise)
            self.assertIn(t, list(S.tareas_con_responsable(self.gise)))
            S.tomar_tarea(self.gise, t)
            t.refresh_from_db()
            self.assertFalse(S.completar_limp(t, ["", " "])[0])
            ok, _ = S.completar_limp(t, ["ACETATO MUJER", "NIÑOS"])
        self.assertTrue(ok)
        t.refresh_from_db()
        self.assertEqual(t.datos["vitrinas"], ["ACETATO MUJER", "NIÑOS"])
        with a_las(MARTES + timedelta(days=1), 10):
            S._generar_limp(MARTES + timedelta(days=1))
        self.assertEqual(Tarea.objects.filter(tipo__codigo="LIMP", estado=Tarea.PENDIENTE).count(), 0)

    def test_panel_muestra_tareas_y_formularios(self):
        Turno.objects.create(usuario=self.ana, fecha=MARTES, hora_entrada=time(9), hora_salida=time(19, 45))
        self.client.force_login(self.ana)
        with a_las(MARTES, 10), mock.patch("incentivos.middleware.dentro_de_horario", return_value=True):
            S._generar_limp(MARTES)
            r = self.client.get(reverse("incentivos:panel"))
            self.assertContains(r, "Tus tareas pendientes")
            t = Tarea.objects.get(tipo__codigo="LIMP", asignada_a=self.ana)
            r = self.client.post(reverse("incentivos:tomar", args=[t.pk]), follow=True)
            self.assertContains(r, "Marca las vitrinas")
            self.client.post(reverse("incentivos:tarea", args=[t.pk]), {"accion": "terminar", "vitrina": ["SOLARES"]})
        t.refresh_from_db()
        self.assertEqual(t.estado, Tarea.APROBADA)


class ListasSoloLunasTests(TestCase):
    def test_encuesta_renovacion_y_reactivacion(self):
        from django.utils import timezone

        from core.seguimiento import clientes_reactivacion_qs, clientes_renovacion_qs, encuestas_pendientes_qs

        hoy = timezone.localdate()
        con = Cliente.objects.create(nombre="CON LUNAS", telefono="987654321")
        sin = Cliente.objects.create(nombre="SOLO MONTURA", telefono="987654322")
        for c, desc, n in ((con, "OD: Luna Monofocal Resina UV", 1), (sin, "MONTURA DE ACETATO", 2)):
            for k, dias in ((0, 10), (10, 400), (20, 600)):
                t = TicketVenta.objects.create(numero=n + k, cliente=c, fecha_emision=hoy - timedelta(days=dias),
                                               total=100, a_cuenta=100, saldo=0)
                DetalleTicketVenta.objects.create(ticket_numero=t, descripcion=desc, cantidad=1, precio=100)
                if dias == 10:
                    o = OrdenTrabajo.objects.create(ticket=t, estado="ENTREGADO")
                    OrdenTrabajo.objects.filter(pk=o.pk).update(ts_entregado=timezone.now() - timedelta(days=10))
        self.assertEqual([o.ticket.cliente for o in encuestas_pendientes_qs(hoy)], [con])
        # renovación/reactivación por la última compra de lunas
        hoy2 = hoy + timedelta(days=0)
        self.assertNotIn(sin, list(clientes_renovacion_qs(hoy2)) + list(clientes_reactivacion_qs(hoy2)))

    def test_renovacion_cuenta_desde_la_ultima_compra_de_lunas(self):
        from django.utils import timezone

        from core.seguimiento import clientes_renovacion_qs

        hoy = timezone.localdate()
        c = Cliente.objects.create(nombre="LUNAS HACE 13 MESES", telefono="987654323", Edad=40)
        m = Cliente.objects.create(nombre="SOLO PERNOS", telefono="987654324", Edad=40)
        for cli, desc, dias, n in ((c, "Resina con UV + AR", 400, 50), (c, "TORNILLO", 20, 51),
                                   (m, "TORNILLO", 400, 52)):
            t = TicketVenta.objects.create(numero=n, cliente=cli, fecha_emision=hoy - timedelta(days=dias),
                                           total=10, a_cuenta=10, saldo=0)
            DetalleTicketVenta.objects.create(ticket_numero=t, descripcion=desc, cantidad=1, precio=10)
        lista = list(clientes_renovacion_qs(hoy))
        self.assertIn(c, lista)
        self.assertNotIn(m, lista)
        self.assertEqual(next(x for x in lista if x == c).ultimo_ticket, 50)


@override_settings(STORAGES=MEMORIA, SECURE_SSL_REDIRECT=False)
class ExtraVisibleTests(TestCase):
    def test_trabajador_y_gerencia_ven_las_horas_extra(self):
        u, t = trabajador("Ana", "SUPERVISOR")
        Turno.objects.create(usuario=u, fecha=JUEVES, hora_entrada=time(9), hora_salida=time(19, 45))
        TicketVenta.objects.create(numero=2900, vendedor="Ana", fecha_emision=JUEVES, total=1, a_cuenta=1, saldo=0)
        TicketVenta.objects.filter(numero=2900).update(hora_emision=time(19, 30))
        with a_las(JUEVES, 9):
            S.marcar(u, "entrada")
        with a_las(JUEVES, 20, 15):
            S.marcar(u, "salida")
        with a_las(JUEVES, 21), mock.patch("incentivos.middleware.dentro_de_horario", return_value=True):
            self.client.force_login(u)
            r = self.client.get(reverse("incentivos:panel"))
            self.assertContains(r, "Horas extra aprobadas")
            self.assertContains(r, "Por aprobar: <b>30 min</b>", html=False)
            jefe = User.objects.create_superuser("jefe", password="x")
            self.client.force_login(jefe)
            r = self.client.get(reverse("incentivos:gerencia"))
            self.assertContains(r, "30 min por aprobar")


@override_settings(STORAGES=MEMORIA, SECURE_SSL_REDIRECT=False)
class TareaAsignadaEnPantallaTests(TestCase):
    def test_se_ve_que_hacer_y_se_termina_con_evidencia(self):
        u, _ = trabajador("Gisela", "VENDEDOR")
        t = Tarea.objects.create(tipo=TipoTarea.objects.get(codigo="ASIGNADA"), asignada_a=u, prioridad=1,
                                 descripcion="Ordenar los estuches del mostrador", puntos=2, estado=Tarea.EN_CURSO)
        self.client.force_login(u)
        with a_las(JUEVES, 10), mock.patch("incentivos.middleware.dentro_de_horario", return_value=True):
            t.inicio = S.ahora()
            t.save()
            r = self.client.get(reverse("incentivos:tarea", args=[t.pk]))
            self.assertContains(r, "Ordenar los estuches del mostrador")
            self.assertContains(r, 'name="evidencia"')
            self.client.post(reverse("incentivos:tarea", args=[t.pk]), {"accion": "terminar", "evidencia": ""})
            t.refresh_from_db()
            self.assertEqual(t.estado, Tarea.EN_CURSO)
            self.client.post(reverse("incentivos:tarea", args=[t.pk]), {"accion": "terminar", "evidencia": "Listo, foto en el grupo"})
        t.refresh_from_db()
        self.assertNotEqual(t.estado, Tarea.EN_CURSO)
