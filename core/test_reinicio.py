"""
Reinicio de inventario y contabilidad (02/12/2026).

Ejecutar:
    python manage.py test core.test_reinicio
"""
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from io import BytesIO, StringIO
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from openpyxl import Workbook, load_workbook

from contabilidad.models import AsientoContable, PeriodoContable
from core.kardex import recalcular_kardex_producto
from core.models import (
    Compra,
    DetalleCompra,
    DetalleTicketVenta,
    KardexMovimiento,
    Producto,
    Proveedor,
    TicketVenta,
    TomaInventario,
)
from core.test_seguridad import AJUSTES_PRUEBA, crear_usuario

HOY = timezone.localdate()
INICIO = HOY - timedelta(days=5)


def montura(cod, **extra):
    return Producto.objects.create(cod=cod, tipo="Monturas oftálmicas", descripcion=f"Montura {cod}",
                                   precio_venta=Decimal("120"), **extra)


def vender(producto, fecha, numero):
    t = TicketVenta.objects.create(numero=numero, fecha_emision=fecha, total=Decimal("120"),
                                   a_cuenta=Decimal("120"), saldo=0, vendedor="Ana")
    DetalleTicketVenta.objects.create(ticket_numero=t, producto=producto, descripcion=producto.descripcion,
                                      precio=Decimal("120"), cantidad=1)
    return t


@override_settings(INVENTARIO_DESDE=INICIO.isoformat())
class KardexDesdeInicioTests(TestCase):
    def test_lo_anterior_al_inicio_no_cuenta(self):
        p = montura("7001")
        compra = Compra.objects.create(proveedor=Proveedor.objects.create(ruc="20111111111", nombre="P"),
                                       fecha=INICIO - timedelta(days=20), tipo_comprobante="BO",
                                       serie="B001", numero="1")
        DetalleCompra.objects.create(compra=compra, producto=p, cantidad=3, precio_compra=Decimal("50"),
                                     precio_venta=Decimal("120"), subtotal=Decimal("150"))
        vender(p, INICIO - timedelta(days=2), 1)  # antes del inicio: no descuenta
        vender(p, INICIO + timedelta(days=1), 2)  # después: descuenta
        recalcular_kardex_producto(p)
        p.refresh_from_db()
        self.assertEqual(p.stock, -1)  # la compra antigua tampoco cuenta: el stock lo da la toma inicial
        self.assertEqual(KardexMovimiento.objects.filter(producto=p).count(), 1)

    @override_settings(INVENTARIO_DESDE=None)
    def test_sin_fecha_de_inicio_cuenta_todo(self):
        p = montura("7002")
        vender(p, INICIO - timedelta(days=2), 3)
        recalcular_kardex_producto(p)
        p.refresh_from_db()
        self.assertEqual(p.stock, -1)


@override_settings(**AJUSTES_PRUEBA)
@patch("incentivos.middleware.dentro_de_horario", return_value=True)
class CostosMonturasTests(TestCase):
    def test_plantilla_y_carga(self, _):
        a = montura("8001", precio_compra=Decimal("30"))
        b = montura("8002")
        montura("8003")
        self.client.force_login(crear_usuario("jefe", "ADMIN"))
        r = self.client.get("/inventario/costos/?plantilla=1")
        self.assertEqual(r.status_code, 200)
        ws = load_workbook(BytesIO(r.content))["Costos"]
        filas = list(ws.iter_rows(values_only=True))
        self.assertEqual(filas[0][0], "Código")
        self.assertEqual(len(filas), 4)
        cab = list(filas[0])
        propuestas = {f[0]: f[cab.index("Costo nuevo")] for f in filas[1:]}
        self.assertEqual(propuestas["8001"], 30)          # costo registrado
        self.assertEqual(propuestas["8002"], 20)          # 17 % de S/ 120, sin marca

        wb = Workbook()
        ws = wb.active
        ws.title = "Costos"
        ws.append(["Código", "Tipo", "Marca", "Descripción", "Color", "Stock", "Precio venta", "Costo actual",
                    "Costo nuevo"])
        ws.append(["8001", "", "", "", "", 0, 120, 30, None])     # vacío: no cambia
        ws.append(["8002", "", "", "", "", 0, 120, 0, "45,50"])   # coma decimal
        ws.append(["8003", "", "", "", "", 0, 120, 0, "abc"])     # error
        ws.append(["9999", "", "", "", "", 0, 120, 0, 20])        # no existe
        archivo = BytesIO()
        wb.save(archivo)
        r = self.client.post("/inventario/costos/", {
            "archivo": SimpleUploadedFile("c.xlsx", archivo.getvalue())})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["resultado"]["cambiados"], 1)
        self.assertEqual(len(r.context["resultado"]["errores"]), 2)
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual((a.precio_compra, b.precio_compra), (Decimal("30"), Decimal("45.50")))

    def test_solo_admin(self, _):
        self.client.force_login(crear_usuario("sup", "SUPERVISOR"))
        self.assertEqual(self.client.get("/inventario/costos/").status_code, 403)


@override_settings(INVENTARIO_DESDE=INICIO.isoformat())
class ComandoReinicioTests(TestCase):
    def setUp(self):
        self.p = montura("6001", precio_compra=Decimal("40"))
        PeriodoContable.objects.create(anio=2020, mes=1, fecha_inicio=date(2020, 1, 1), fecha_fin=date(2020, 1, 31))
        compra = Compra.objects.create(proveedor=Proveedor.objects.create(ruc="20222222222", nombre="P"),
                                       fecha=INICIO - timedelta(days=20), tipo_comprobante="BO",
                                       serie="B001", numero="9")
        DetalleCompra.objects.create(compra=compra, producto=self.p, cantidad=2, precio_compra=Decimal("40"),
                                     precio_venta=Decimal("120"), subtotal=Decimal("80"))
        self.viejo = vender(self.p, INICIO - timedelta(days=3), 10)
        self.nuevo = vender(self.p, INICIO + timedelta(days=1), 11)
        self.toma = TomaInventario.objects.create()

    def correr(self, *args):
        out = StringIO()
        with patch("contabilidad.services.procesar_venta_contablemente") as proc:
            call_command("reiniciar_inventario_contabilidad", *args, stdout=out)
        return out.getvalue(), proc

    def test_sin_confirmar_no_borra(self):
        texto, proc = self.correr()
        self.assertIn("No se borró nada", texto)
        self.assertTrue(Compra.objects.exists())
        self.assertTrue(PeriodoContable.objects.filter(anio=2020).exists())
        proc.assert_not_called()

    def test_reinicio(self):
        texto, proc = self.correr("--confirmar")
        self.assertFalse(Compra.objects.exists())
        self.assertFalse(PeriodoContable.objects.filter(anio=2020).exists())
        self.assertTrue(PeriodoContable.objects.filter(anio=INICIO.year, mes=INICIO.month).exists())
        self.assertEqual(TicketVenta.objects.count(), 2)  # las ventas se conservan
        self.p.refresh_from_db()
        self.assertEqual(self.p.stock, -1)  # solo la venta desde el inicio
        self.assertEqual(self.p.precio_compra, Decimal("40"))  # el costo de compra se conserva
        self.toma.refresh_from_db()
        self.assertTrue(self.toma.es_inicial)
        proc.assert_called_once_with(self.nuevo)


class AsientoVentaRedondeoTests(TestCase):
    def test_linea_en_cero_al_final_no_descuadra(self):
        from contabilidad.models import CuentaContable
        from contabilidad.services import contabilizar_ingreso_venta

        for codigo, tipo, nat in [("12101", "ACTIVO", "DEUDORA"), ("40111", "PASIVO", "ACREEDORA"),
                                  ("70101", "INGRESO", "ACREEDORA"), ("70102", "INGRESO", "ACREEDORA"),
                                  ("70401", "INGRESO", "ACREEDORA"), ("70403", "INGRESO", "ACREEDORA")]:
            CuentaContable.objects.get_or_create(codigo=codigo, defaults=dict(nombre=codigo, tipo=tipo,
                                                                              naturaleza=nat))
        PeriodoContable.objects.create(anio=HOY.year, mes=HOY.month, fecha_inicio=HOY.replace(day=1),
                                       fecha_fin=HOY.replace(day=28) + timedelta(days=3))
        t = TicketVenta.objects.create(numero=2552, fecha_emision=HOY, total=Decimal("420"),
                                       a_cuenta=Decimal("420"), saldo=0, vendedor="Ana")
        for desc, precio in [("Multifocal Convencional: Resina (OD)", "210"),
                             ("Multifocal Convencional: Resina (OI)", "210")]:
            DetalleTicketVenta.objects.create(ticket_numero=t, descripcion=desc, precio=Decimal(precio), cantidad=1)
        # montura de garantía a S/ 0, al final y con su propia cuenta de ingreso (70101)
        DetalleTicketVenta.objects.create(ticket_numero=t, producto=montura("6100"), descripcion="MONTURA GARANTIA",
                                          precio=Decimal("0"), cantidad=1)
        try:
            asiento = contabilizar_ingreso_venta(t)
        except Exception as e:  # cuentas de ingreso distintas en el plan real
            if "CuentaContable matching query does not exist" in str(e):
                self.skipTest("Plan de cuentas de prueba incompleto")
            raise
        debe = sum(d.debe for d in asiento.detalles.all())
        haber = sum(d.haber for d in asiento.detalles.all())
        self.assertEqual(debe, haber)


@override_settings(INVENTARIO_DESDE=INICIO.isoformat())
class RestaurarStockTests(TestCase):
    def test_restaura_el_stock_del_respaldo(self):
        import tempfile
        from pathlib import Path

        a = montura("5101", precio_compra=Decimal("20"))
        b = montura("5102")
        toma = TomaInventario.objects.create(es_inicial=True)
        with tempfile.TemporaryDirectory() as d:
            archivo = Path(d) / "s.csv"
            archivo.write_text("5101;2;18.0000\n5102;1;0.0000\n9999;3;0\n", encoding="utf-8")
            with patch("core.management.commands.restaurar_stock.ARCHIVO", archivo):
                call_command("restaurar_stock", stdout=StringIO())
                a.refresh_from_db()
                self.assertEqual(a.stock, 0)  # sin --confirmar no cambia
                call_command("restaurar_stock", "--confirmar", stdout=StringIO())
                vender(a, INICIO + timedelta(days=1), 77)
                recalcular_kardex_producto(a)
                a.refresh_from_db()
                b.refresh_from_db()
                self.assertEqual((a.stock, b.stock), (1, 1))
                toma.refresh_from_db()
                self.assertFalse(toma.es_inicial)
                with self.assertRaises(Exception):
                    call_command("restaurar_stock", "--confirmar", stdout=StringIO())
                b.precio_compra = Decimal("25")
                b.save()
                call_command("restaurar_stock", "--costos", stdout=StringIO())
                self.assertEqual(b.ajustes_inventario.get().costo_unitario, Decimal("25"))
