"""
Monturas vendidas escribiendo la descripción a mano (09/12/2026).

    python manage.py test core.test_ventas_sin_codigo
"""
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core import inventario as inv
from core.models import DetalleTicketVenta, LecturaInventario, Producto, TicketVenta, TomaInventario
from core.test_seguridad import AJUSTES_PRUEBA


@override_settings(**AJUSTES_PRUEBA, INVENTARIO_DESDE=None)
@patch("incentivos.middleware.dentro_de_horario", return_value=True)
class VentasSinCodigoTests(TestCase):
    def setUp(self):
        self.loreley = Producto.objects.create(cod="20001662", tipo="Monturas oftálmicas",
                                               descripcion="MONTURA LORELEY ML2099-01", stock=1, precio_venta=120)
        Producto.objects.create(cod="20001803", tipo="Monturas oftálmicas",
                                descripcion="MONTURA M/C ACETATO LORELEY ML2099 - 09", stock=1, precio_venta=120)
        self.t = TicketVenta.objects.create(numero=2752, vendedor="Ana", fecha_emision=timezone.localdate(),
                                            total=80, a_cuenta=80, saldo=0)
        self.d = DetalleTicketVenta.objects.create(ticket_numero=self.t, descripcion="MONTURA DE ACETATO LORELEY ML2099-01",
                                                   cantidad=1, precio=Decimal("80"))
        DetalleTicketVenta.objects.create(ticket_numero=self.t, descripcion="Monofocal Lejos: Resina UV", cantidad=1, precio=1)

    def test_busca_por_modelo(self, _):
        self.assertEqual(inv.buscar_montura_por_descripcion("MONTURA DE ACETATO LORELEY ML2099-01"), self.loreley)
        self.assertIsNone(inv.buscar_montura_por_descripcion("MONTURA DE METAL TENDENCIA HOMBRE MC"))
        self.assertEqual([d.pk for d in inv.ventas_montura_sin_codigo()], [self.d.pk])

    def test_vincular_baja_el_stock(self, _):
        from core.kardex import recalcular_kardex_producto

        recalcular_kardex_producto(self.loreley)  # stock según el kardex (sin entradas en la prueba)
        antes = Producto.objects.get(pk=self.loreley.pk).stock
        jefe = User.objects.create_superuser("jefe", password="x")
        self.client.force_login(jefe)
        r = self.client.get(reverse("ventas_sin_codigo"))
        self.assertContains(r, "ML2099-01")
        self.assertContains(r, 'value="20001662"')
        self.client.post(reverse("ventas_sin_codigo"), {"detalle": self.d.pk, "cod": "20001662"})
        self.d.refresh_from_db()
        self.loreley.refresh_from_db()
        self.assertEqual(self.d.producto, self.loreley)
        self.assertEqual(self.loreley.stock, antes - 1)
        self.assertEqual(inv.ventas_montura_sin_codigo(), [])

    def test_resumen_tienda_cuenta_vendidas_tras_escanear(self, _):
        u = User.objects.create_user("jose", password="x")
        toma = TomaInventario.objects.create(estado=TomaInventario.Estado.EN_CONTEO)
        hace = timezone.now() - timezone.timedelta(hours=3)
        LecturaInventario.objects.create(toma=toma, producto=self.loreley, codigo_leido="20001662",
                                         zona="Acetato", usuario=u, fecha_hora=hace)
        self.t.hora_emision = timezone.localtime().time()
        self.t.save()
        inv.vincular_venta(self.d, self.loreley)
        r = inv.resumen_tienda(toma)
        self.assertEqual((r["zonas"][0]["total"], r["zonas"][0]["vendidas"], r["vendidas"]), (1, 1, 1))
