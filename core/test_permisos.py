"""
Permisos por rol (01/12/2026).

- Eliminar ventas, recibos y clientes: solo Administrador o superusuario.
- Módulo Caja: Administrador, Supervisor y Caja.

Ejecutar:
    python manage.py test core.test_permisos
"""
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from core.models import CajaDia, Cliente, DetalleTicketVenta, MovimientoCaja, TicketVenta, TomaInventario
from core.test_seguridad import AJUSTES_PRUEBA, crear_usuario


@override_settings(**AJUSTES_PRUEBA)
@patch("incentivos.middleware.dentro_de_horario", return_value=True)
class PermisosTests(TestCase):
    def entrar(self, rol, **extra):
        user = crear_usuario(f"u_{rol.lower()}_{len(extra)}", rol, **extra)
        self.client.force_login(user)
        return user

    def recibo(self):
        t = TicketVenta.objects.create(numero=55, total=Decimal("100"), a_cuenta=0, saldo=Decimal("100"),
                                       vendedor="Ana")
        d1 = DetalleTicketVenta.objects.create(ticket_numero=t, descripcion="A", precio=Decimal("60"), cantidad=1)
        DetalleTicketVenta.objects.create(ticket_numero=t, descripcion="B", precio=Decimal("40"), cantidad=1)
        return t, d1

    # ---------- Clientes ----------
    def test_solo_admin_elimina_clientes(self, _):
        for rol in ("VENDEDOR", "CAJA", "SUPERVISOR", "TALLER"):
            with self.subTest(rol=rol):
                self.entrar(rol)
                c = Cliente.objects.create(nombre="Cliente X")
                self.assertEqual(self.client.post(f"/clientes/{c.id}/eliminar/").status_code, 403)
                self.assertTrue(Cliente.objects.filter(pk=c.pk).exists())
        self.entrar("ADMIN")
        c = Cliente.objects.create(nombre="Cliente Y")
        self.client.post(f"/clientes/{c.id}/eliminar/")
        self.assertFalse(Cliente.objects.filter(pk=c.pk).exists())

    def test_superusuario_elimina_aunque_su_rol_no_sea_admin(self, _):
        self.entrar("VENDEDOR", superuser=True)
        c = Cliente.objects.create(nombre="Cliente Z")
        self.client.post(f"/clientes/{c.id}/eliminar/")
        self.assertFalse(Cliente.objects.filter(pk=c.pk).exists())

    def test_boton_eliminar_cliente_solo_para_admin(self, _):
        c = Cliente.objects.create(nombre="Cliente W")
        enlace = f'href="/clientes/{c.id}/eliminar/"'
        self.entrar("VENDEDOR")
        r = self.client.get("/clientes/")
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, enlace)
        self.entrar("ADMIN")
        self.assertContains(self.client.get("/clientes/"), enlace)

    # ---------- Ventas ----------
    def test_solo_admin_elimina_ventas_y_recibos(self, _):
        t, d1 = self.recibo()
        for rol in ("VENDEDOR", "CAJA", "SUPERVISOR"):
            with self.subTest(rol=rol):
                self.entrar(rol)
                self.assertEqual(self.client.post(f"/ventas/{d1.id}/eliminar/").status_code, 403)
                self.assertEqual(self.client.post(f"/ventas/recibo/{t.id}/eliminar/").status_code, 403)
        self.assertTrue(TicketVenta.objects.filter(pk=t.pk).exists())
        self.assertEqual(t.detalles.count(), 2)
        self.entrar("ADMIN")
        self.client.post(f"/ventas/recibo/{t.id}/eliminar/")
        self.assertFalse(TicketVenta.objects.filter(pk=t.pk).exists())

    def test_botones_eliminar_venta_solo_para_admin(self, _):
        self.recibo()
        self.entrar("CAJA")
        r = self.client.get("/ventas/")
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "Eliminar Recibo")

    # ---------- Caja ----------
    def test_caja_entra_al_modulo_caja(self, _):
        self.entrar("CAJA")
        r = self.client.get("/caja/")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.get(r["Location"]).status_code, 200)
        self.assertContains(self.client.get("/saldos/"), "Saldos")
        menu = self.client.get("/clientes/").content.decode()
        self.assertIn('href="/caja/"', menu)

    def test_supervisor_entra_al_modulo_caja(self, _):
        self.entrar("SUPERVISOR")
        self.assertEqual(self.client.get("/caja/").status_code, 302)

    def test_vendedor_y_taller_no_entran_a_caja(self, _):
        hoy = timezone.localdate().isoformat()
        for rol in ("VENDEDOR", "TALLER"):
            with self.subTest(rol=rol):
                self.entrar(rol)
                self.assertEqual(self.client.get("/caja/").status_code, 403)
                self.assertEqual(self.client.get(f"/caja/{hoy}/").status_code, 403)

    def test_caja_borra_movimiento_con_caja_abierta(self, _):
        self.entrar("CAJA")
        caja = CajaDia.objects.create(fecha=timezone.localdate())
        mov = MovimientoCaja.objects.create(caja=caja, tipo="IN", monto=Decimal("50"))
        self.client.post(f"/caja/movimiento/{mov.id}/eliminar/")
        self.assertFalse(MovimientoCaja.objects.filter(id=mov.id).exists())


@override_settings(**AJUSTES_PRUEBA)
@patch("incentivos.middleware.dentro_de_horario", return_value=True)
class InventarioTallerTests(TestCase):
    def test_biselador_escanea_inventario(self, _):
        toma = TomaInventario.objects.create()
        self.client.force_login(crear_usuario("bisel", "TALLER"))
        self.assertEqual(self.client.get("/inventario/").status_code, 200)
        self.assertEqual(self.client.get(f"/inventario/{toma.pk}/escanear/").status_code, 200)
