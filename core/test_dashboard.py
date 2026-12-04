"""
Pruebas del dashboard de gerencia.

Ejecutar:
    python manage.py test core.test_dashboard
"""
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from core import dashboard_datos as dd
from core.models import CajaDia, Cliente, DetalleTicketVenta, OrdenTrabajo, TicketVenta
from core.test_seguridad import AJUSTES_PRUEBA

HOY = date(2026, 11, 15)
AHORA = timezone.make_aware(datetime(2026, 11, 15, 20, 0))


def ticket(numero, fecha, total, vendedor="Ana", cliente=None, lineas=()):
    t = TicketVenta.objects.create(numero=numero, fecha_emision=fecha, total=Decimal(total),
                                   a_cuenta=Decimal(total), saldo=0, vendedor=vendedor, cliente=cliente)
    for desc, precio, cant in lineas:
        DetalleTicketVenta.objects.create(ticket_numero=t, descripcion=desc, precio=Decimal(precio), cantidad=cant)
    return t


def usuario(nombre, rol):
    u = User.objects.create_user(nombre, password="Clave-segura-123")
    u.profile.rol = rol
    u.profile.save()
    return u


@override_settings(**AJUSTES_PRUEBA)
class CalculosTest(TestCase):
    def test_solo_cuenta_el_sistema_nuevo_en_2026(self):
        ticket(10, date(2026, 11, 3), "300")
        ticket(1_000_000_500, date(2026, 11, 3), "900")  # sistema antiguo con fecha 2026
        self.assertEqual(dd.venta(date(2026, 11, 1), HOY), Decimal("300"))

    def test_antes_de_2026_cuenta_el_sistema_antiguo(self):
        ticket(1_000_000_100, date(2025, 11, 3), "500")
        ticket(20, date(2025, 11, 3), "70")
        self.assertEqual(dd.venta(date(2025, 11, 1), date(2025, 11, 30)), Decimal("500"))

    def test_metas_proyeccion_y_comparacion(self):
        ticket(1, date(2026, 11, 2), "15000")
        ticket(1_000_000_001, date(2025, 11, 5), "10000")
        ticket(1_000_000_002, date(2025, 11, 20), "99999")  # fuera de los mismos días
        m = dd.metas_mes(HOY, HOY)
        self.assertEqual(m["venta"], 15000)
        self.assertEqual(m["dias_pasados"], 15)
        self.assertAlmostEqual(m["proyeccion"], 30000)
        self.assertEqual(m["vs_ant"], 50.0)
        self.assertTrue(m["en_curso"])
        self.assertAlmostEqual(m["por_dia_equilibrio"], (51400 - 15000) / 15)

    def test_mes_cerrado_sin_proyeccion(self):
        ticket(1, date(2026, 10, 2), "52000")
        m = dd.metas_mes(date(2026, 10, 31), HOY)
        self.assertFalse(m["en_curso"])
        self.assertTrue(m["equilibrio_alcanzado"])

    def test_mezcla_marca_y_digitales(self):
        ticket(1, date(2026, 11, 3), "900", lineas=[
            ("MONTURA ACETATO", "250", 1),  # de marca por precio (> 190)
            ("Multifocal Digital: Resina UV + AR (OD)", "350", 1),
            ("Multifocal Digital: Resina UV + AR (OI)", "350", 1),
        ])
        ticket(2, date(2026, 11, 4), "300", lineas=[
            ("MONTURA DE ACETATO", "90", 1),
            ("Monofocal Lejos: Resina Blue Protect PREMIUM DIGITAL (OD)", "105", 2),
        ])
        ticket(3, date(2026, 11, 5), "80", lineas=[
            ("Monofocal Lejos: Resina UV + AR + Fotomatic (OD)", "80", 1),
        ])
        z = dd.mezcla(date(2026, 11, 1), HOY)
        self.assertEqual(z["monturas"], 2)
        self.assertEqual(z["marca_unidades"], 1)
        self.assertEqual(z["marca_monto"], 250)
        self.assertEqual(z["multi_digital"], {"tickets": 1, "monto": 700})
        self.assertEqual(z["mono_digital"], {"tickets": 1, "monto": 210})
        self.assertEqual(z["blue_foto_pct"], 67)  # tickets 2 y 3 de 3

    def test_clientes_nuevos_y_recurrentes(self):
        viejo = Cliente.objects.create(nombre="A")
        nuevo = Cliente.objects.create(nombre="B")
        ticket(1, date(2026, 9, 1), "100", cliente=viejo)
        ticket(2, date(2026, 11, 2), "100", cliente=viejo)
        ticket(3, date(2026, 11, 2), "100", cliente=nuevo)
        self.assertEqual(dd.clientes(date(2026, 11, 1), HOY),
                         {"nuevos": 1, "recurrentes": 1, "pct_recurrentes": 50})

    def test_operacion_puntualidad_y_pasos(self):
        tz = timezone.get_current_timezone()
        t1 = ticket(1, date(2026, 11, 3), "200", lineas=[("Monofocal Lejos: Resina (OD)", "100", 1)])
        t1.fecha_entrega, t1.hora_entrega = "2026-11-04", "18:00"
        t1.save()
        t2 = ticket(2, date(2026, 11, 3), "200", lineas=[("Monofocal Lejos: Resina (OD)", "100", 1)])
        t2.fecha_entrega, t2.hora_entrega = "2026-11-04", "18:00"
        t2.save()
        ticket(3, date(2026, 11, 3), "30", lineas=[("LIQUIDO DE LIMPIEZA", "30", 1)])  # sin lunas
        base = datetime(2026, 11, 4, 12, 0, tzinfo=tz)
        OrdenTrabajo.objects.create(ticket=t1, estado="ENTREGADO", ts_lab_pedido=base, ts_biselado=base,
                                    ts_uv=base, ts_listo=base, ts_entregado=base)
        OrdenTrabajo.objects.create(ticket=t2, estado="LISTO", ts_lab_pedido=base,
                                    ts_listo=base + timedelta(hours=10))
        o = dd.operacion(date(2026, 11, 1), HOY, AHORA)
        self.assertEqual(o["ordenes"], 2)
        self.assertEqual((o["a_tiempo"], o["atrasados"], o["puntualidad"]), (1, 1, 50))
        self.assertEqual(o["completas"], 1)
        pasos = {p["nombre"]: p for p in o["pasos"]}
        self.assertEqual(pasos["Biselado"]["pct"], 50)
        self.assertEqual(pasos["Entregado"]["txt"], "1 · 1 por recoger")

    def test_caja_cerrada_con_arqueo(self):
        ticket(1, date(2026, 11, 3), "100")
        ticket(2, date(2026, 11, 4), "100")
        CajaDia.objects.create(fecha=date(2026, 11, 3), cerrada=True, arqueo_efectivo=Decimal("100"))
        CajaDia.objects.create(fecha=date(2026, 11, 4), cerrada=False)
        o = dd.operacion(date(2026, 11, 1), HOY, AHORA)
        self.assertEqual((o["caja_cerradas"], o["caja_dias"]), (1, 2))

    def test_periodos(self):
        self.assertEqual(dd.rango_periodo("semana", HOY)[1], date(2026, 11, 9))
        self.assertEqual(dd.rango_periodo("mes_anterior", HOY)[1:], (date(2026, 10, 1), date(2026, 10, 31)))
        self.assertEqual(dd.rango_periodo("fechas", HOY, "2026-11-20", "2026-11-01")[1:],
                         (date(2026, 11, 1), HOY))
        self.assertEqual(dd.rango_periodo("xx", HOY)[0], "mes")

    def test_serie_por_mes_si_el_rango_es_largo(self):
        unidad, serie = dd.serie_ventas(date(2026, 1, 1), HOY)
        self.assertEqual(unidad, "mes")
        self.assertEqual(len(serie), 11)


@override_settings(**AJUSTES_PRUEBA)
@patch("incentivos.middleware.dentro_de_horario", return_value=True)
class AccesoTest(TestCase):
    def test_admin_ve_el_dashboard(self, _):
        self.client.force_login(usuario("jefe", "ADMIN"))
        ticket(1, timezone.localdate(), "250", lineas=[("Monofocal Lejos: Resina (OD)", "100", 1)])
        r = self.client.get("/dashboard/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Operación")
        for p in ("hoy", "semana", "mes_anterior", "anio"):
            self.assertEqual(self.client.get(f"/dashboard/?periodo={p}").status_code, 200)
        r = self.client.get("/dashboard/?periodo=fechas&desde=2026-01-01&hasta=2026-03-31")
        self.assertEqual(r.status_code, 200)

    def test_supervisor_ve_los_datos(self, _):
        self.client.force_login(usuario("sup", "SUPERVISOR"))
        r = self.client.get("/dashboard/data/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("metas", r.json())

    def test_vendedor_va_a_registrar_venta(self, _):
        self.client.force_login(usuario("ven", "VENDEDOR"))
        r = self.client.get("/dashboard/")
        self.assertRedirects(r, "/ventas/registro/", fetch_redirect_response=False)
        self.assertEqual(self.client.get("/dashboard/data/").status_code, 403)

    def test_taller_va_a_ordenes(self, _):
        self.client.force_login(usuario("tal", "TALLER"))
        r = self.client.get("/dashboard/")
        self.assertRedirects(r, "/operador/ordenes/", fetch_redirect_response=False)

    def test_caja_no_ve_el_dashboard(self, _):
        self.client.force_login(usuario("caj", "CAJA"))
        self.assertEqual(self.client.get("/dashboard/data/").status_code, 403)


class SemanaTest(TestCase):
    def test_semana_contra_el_anio_anterior(self):
        # viernes 4/12/2026: semana del lunes 30/11 al domingo 6/12
        ticket(1, date(2026, 11, 30), "1000")
        ticket(2, date(2026, 12, 1), "700")
        ticket(3, date(2026, 12, 5), "999")  # después de hoy: no se dibuja
        ticket(1_000_000_001, date(2025, 12, 1), "1100")  # lunes 1/12/2025 (364 días antes del 30/11/2026)
        ticket(1_000_000_002, date(2025, 12, 6), "2000")  # sábado
        w = dd.semana_vs_anio_anterior(date(2026, 12, 4), date(2026, 12, 4))
        self.assertEqual(w["desde"], date(2026, 11, 30))
        self.assertEqual([x["actual"] for x in w["filas"]], [1000, 700, 0, 0, 0, None, None])
        self.assertEqual(w["filas"][0]["anterior"], 1100)
        self.assertEqual(w["filas"][5]["anterior"], 2000)
        self.assertEqual((w["total_act"], w["total_ant_mismos"], w["total_ant_semana"]), (1700, 1100, 3100))
        self.assertEqual(w["dias_con_dato"], 5)
        self.assertEqual(w["linea_act"].count(","), 5)
