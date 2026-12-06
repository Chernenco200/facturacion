"""
Asiento de apertura desde Excel (06/12/2026).

Ejecutar:
    python manage.py test contabilidad.test_apertura
"""
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from openpyxl import load_workbook

from contabilidad import apertura
from contabilidad.models import AsientoContable, CuentaContable, PeriodoContable
from contabilidad.test_caja_propuestas import cuenta
from core.models import Cliente, PagoTicket, TicketVenta
from core.test_seguridad import AJUSTES_PRUEBA

INICIO = date(2026, 12, 1)


def llenar(contenido, valores):
    """Pone montos en la hoja Apertura y reemplaza las fórmulas por su valor (como si Excel las calculara)."""
    wb = load_workbook(BytesIO(contenido))
    ws = wb[apertura.HOJA]
    for r in range(4, ws.max_row + 1):
        cod = ws.cell(row=r, column=1).value
        c = ws.cell(row=r, column=4)
        if cod in valores:
            c.value = valores[cod]
        elif isinstance(c.value, str) and c.value.startswith("="):
            c.value = 0
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


@override_settings(**AJUSTES_PRUEBA, INVENTARIO_DESDE=INICIO.isoformat())
@patch("incentivos.middleware.dentro_de_horario", return_value=True)
class AperturaTests(TestCase):
    def setUp(self):
        self.jefe = User.objects.create_superuser("jefe", password="x")
        self.client.force_login(self.jefe)
        PeriodoContable.objects.create(anio=2026, mes=12, fecha_inicio=INICIO, fecha_fin=date(2026, 12, 31))
        A, P, K = CuentaContable.TipoCuenta.ACTIVO, CuentaContable.TipoCuenta.PASIVO, CuentaContable.TipoCuenta.PATRIMONIO
        for cod, tipo in [("10101", A), ("10401", A), ("10402", A), ("12101", A), ("33605", A),
                          ("40111", P), ("45101", P), ("50101", K), ("20101", A)]:
            cuenta(cod, cod, tipo)
        cli = Cliente.objects.create(nombre="Cliente con saldo")
        self.viejo = TicketVenta.objects.create(numero=50, cliente=cli, vendedor="Ana", fecha_emision=date(2026, 11, 20),
                                                total=Decimal("500"), a_cuenta=Decimal("200"), saldo=Decimal("300"))

    def test_plantilla_trae_los_clientes_con_saldo(self, _):
        r = self.client.get(reverse("contabilidad:asiento_apertura") + "?plantilla=1")
        self.assertEqual(r.status_code, 200)
        wb = load_workbook(BytesIO(r.content))
        self.assertIn(apertura.HOJA, wb.sheetnames)
        valores = [c.value for c in wb[apertura.HOJA_CLIENTES]["B"]]
        self.assertIn(50, valores)

    def test_cuadra_con_capital_y_registra(self, _):
        contenido = llenar(apertura.plantilla_excel(),
                           {"10101": 100, "10401": 5000, "12101": 300, "33605": 12000, "40111": 900, "45101": 6000})
        filas = apertura.leer_excel(BytesIO(contenido))
        lineas, capital = apertura.construir_lineas(filas)
        self.assertEqual(capital, Decimal("10500.00"))
        self.assertEqual(sum(l["debe"] for l in lineas), sum(l["haber"] for l in lineas))
        asiento, previo = apertura.registrar(filas)
        self.assertIsNone(previo)
        self.assertEqual(asiento.tipo, AsientoContable.TipoAsiento.APERTURA)
        self.assertEqual(asiento.fecha, INICIO)
        self.assertEqual(asiento.estado, AsientoContable.Estado.CONTABILIZADO)
        # volver a subir anula el anterior
        asiento2, previo2 = apertura.registrar(filas)
        self.assertEqual(previo2.pk, asiento.pk)
        self.assertEqual(AsientoContable.objects.filter(origen=apertura.ORIGEN).exclude(
            estado=AsientoContable.Estado.ANULADO).count(), 1)

    def test_por_la_pantalla(self, _):
        contenido = llenar(apertura.plantilla_excel(), {"10101": 50, "45101": 20})
        url = reverse("contabilidad:asiento_apertura")
        r = self.client.post(url, {"accion": "previsualizar",
                                   "archivo": SimpleUploadedFile("a.xlsx", contenido)})
        self.assertContains(r, "Vista previa del asiento")
        self.assertContains(r, "Capital (diferencia de apertura)")
        r = self.client.post(url, {"accion": "registrar"}, follow=True)
        self.assertContains(r, "registrado")
        self.assertTrue(AsientoContable.objects.filter(origen=apertura.ORIGEN).exists())

    def test_monturas_y_formulas_sin_valor(self, _):
        contenido = llenar(apertura.plantilla_excel(), {"10101": 50})
        wb = load_workbook(BytesIO(contenido))
        ws = wb[apertura.HOJA]
        for r in range(4, ws.max_row + 1):
            if ws.cell(row=r, column=1).value == "20101":
                ws.cell(row=r, column=3).value = "Debe"
                ws.cell(row=r, column=4).value = 999
        buf = BytesIO()
        wb.save(buf)
        with self.assertRaises(ValidationError) as e:
            apertura.leer_excel(BytesIO(buf.getvalue()))
        self.assertIn("monturas", " ".join(e.exception.messages).lower())
        # plantilla sin abrir en Excel: fórmulas sin resultado
        with self.assertRaises(ValidationError) as e:
            apertura.leer_excel(BytesIO(apertura.plantilla_excel()))
        self.assertIn("guárdalo", " ".join(e.exception.messages))

    def test_cobro_anterior_al_inicio_no_se_contabiliza(self, _):
        from django.utils import timezone

        from contabilidad.services import contabilizar_cobros_ticket

        PeriodoContable.objects.create(anio=2026, mes=11, fecha_inicio=date(2026, 11, 1), fecha_fin=date(2026, 11, 30))
        hora = lambda d: timezone.make_aware(timezone.datetime(d.year, d.month, d.day, 12))  # noqa: E731
        PagoTicket.objects.create(ticket=self.viejo, medio_pago="EFECTIVO", monto=Decimal("200"),
                                  fecha_hora=hora(date(2026, 11, 20)))
        PagoTicket.objects.create(ticket=self.viejo, medio_pago="YAPE", monto=Decimal("300"),
                                  fecha_hora=hora(INICIO + timedelta(days=3)))
        contabilizar_cobros_ticket(self.viejo)
        cobros = AsientoContable.objects.filter(origen="COBRO_TICKET").exclude(estado=AsientoContable.Estado.ANULADO)
        self.assertEqual(cobros.count(), 1)
        self.assertEqual(cobros.get().fecha, INICIO + timedelta(days=3))
