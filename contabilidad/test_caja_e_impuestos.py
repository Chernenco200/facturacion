"""
06/12/2026: clasificar movimientos manuales de caja en una cuenta, pagos de IGV y
renta, y propuestas de sueldos de gerencia, Puntos IC y bono de ventas.

    python manage.py test contabilidad.test_caja_e_impuestos
"""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from contabilidad.models import (AsientoContable, ConceptoOperacion, CuentaContable, GastoRecurrente,
                                 PeriodoContable, PropuestaGastoMensual)
from contabilidad.test_caja_propuestas import cuenta
from core.models import CajaDia, MovimientoCaja
from core.test_seguridad import AJUSTES_PRUEBA

HOY = timezone.localdate()
A, P, K, I, G = (CuentaContable.TipoCuenta.ACTIVO, CuentaContable.TipoCuenta.PASIVO,
                 CuentaContable.TipoCuenta.PATRIMONIO, CuentaContable.TipoCuenta.INGRESO,
                 CuentaContable.TipoCuenta.GASTO)


@override_settings(**AJUSTES_PRUEBA, INVENTARIO_DESDE=None)
@patch("incentivos.middleware.dentro_de_horario", return_value=True)
class CajaEImpuestosTests(TestCase):
    def setUp(self):
        self.jefe = User.objects.create_superuser("jefe", password="x")
        self.client.force_login(self.jefe)
        self.periodo = PeriodoContable.objects.create(
            anio=HOY.year, mes=HOY.month, fecha_inicio=HOY.replace(day=1),
            fecha_fin=(HOY.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1))
        for cod, tipo in [("10101", A), ("10401", A), ("10402", A), ("50101", K), ("45202", P), ("75903", I),
                          ("40111", P), ("40171", P), ("14101", A)]:
            cuenta(cod, cod, tipo)
        self.caja = CajaDia.objects.create(fecha=HOY)

    def mov(self, tipo, medio, monto, desc):
        return MovimientoCaja.objects.create(caja=self.caja, tipo=tipo, medio_pago=medio, monto=Decimal(monto),
                                             descripcion=desc, fuente="MANUAL", categoria="OTRO")

    def lineas(self, asiento):
        return [(d.cuenta.codigo, d.debe, d.haber) for d in asiento.detalles.order_by("secuencia")]

    def test_ingreso_aporte_del_duenio(self, _):
        m = self.mov("IN", "EFECTIVO", "500", "Aporte Jerry para sencillo")
        r = self.client.get(reverse("contabilidad:caja_clasificar", args=[m.pk]))
        self.assertContains(r, "Aporte del dueño")
        r = self.client.post(reverse("contabilidad:caja_clasificar", args=[m.pk]), {"cuenta": "50101", "glosa": ""})
        self.assertRedirects(r, reverse("contabilidad:pendientes_contables"), fetch_redirect_response=False)
        m.refresh_from_db()
        self.assertEqual(m.estado_contable, "CONTABILIZADO")
        self.assertEqual(self.lineas(m.asiento_contable),
                         [("10101", Decimal("500"), 0), ("50101", 0, Decimal("500"))])

    def test_egreso_adelanto_por_yape_y_otra_cuenta(self, _):
        m = self.mov("OUT", "YAPE", "150", "Adelanto Ana")
        self.client.post(reverse("contabilidad:caja_clasificar", args=[m.pk]),
                         {"cuenta": "otra", "otra_cuenta": "14101"})
        m.refresh_from_db()
        self.assertEqual(self.lineas(m.asiento_contable),
                         [("14101", Decimal("150"), 0), ("10401", 0, Decimal("150"))])
        # misma cuenta que el medio: error, no se contabiliza
        m2 = self.mov("OUT", "YAPE", "80", "Paso a banco")
        r = self.client.post(reverse("contabilidad:caja_clasificar", args=[m2.pk]), {"cuenta": "10401"})
        self.assertContains(r, "misma")
        m2.refresh_from_db()
        self.assertEqual(m2.estado_contable, "PENDIENTE")

    def test_pago_de_igv_y_renta(self, _):
        url = reverse("contabilidad:impuestos_mensuales") + f"?periodo={self.periodo.pk}"
        r = self.client.get(url)
        self.assertContains(r, "Pagos a SUNAT")
        self.client.post(url, {"periodo": self.periodo.pk, "accion": "pago", "impuesto": "RENTA",
                               "fecha": HOY.isoformat(), "monto": "120", "cuenta_pago": "10401",
                               "referencia": "F621 123"})
        a = AsientoContable.objects.get(origen="PAGO_RENTA")
        self.assertEqual(self.lineas(a), [("40171", Decimal("120.00"), 0), ("10401", 0, Decimal("120.00"))])
        self.assertEqual(a.origen_id, self.periodo.pk)
        r = self.client.get(url)
        self.assertEqual(r.context["pagos"]["renta"]["pagado"], Decimal("120.00"))
        self.client.post(url, {"periodo": self.periodo.pk, "accion": "anular_pago", "asiento": a.pk})
        a.refresh_from_db()
        self.assertEqual(a.estado, AsientoContable.Estado.ANULADO)
        self.client.post(url, {"periodo": self.periodo.pk, "accion": "pago", "impuesto": "IGV",
                               "fecha": HOY.isoformat(), "monto": "0", "cuenta_pago": "10401"})
        self.assertFalse(AsientoContable.objects.filter(origen="PAGO_IGV").exists())

    def test_propuestas_de_gerencia_puntos_y_bono(self, _):
        from contabilidad.gastos_recurrentes import generar_propuestas
        from incentivos.models import Trabajador

        u = User.objects.create_user("ana", password="x")
        Trabajador.objects.create(usuario=u, nombre_vendedor="Ana")
        gasto = cuenta("62105", "Comisiones", G)
        con = ConceptoOperacion.objects.create(codigo="X-COM", nombre="Comisiones", cuenta_contable=gasto)
        GastoRecurrente.objects.all().delete()
        pic = GastoRecurrente.objects.create(nombre="Pago de Puntos IC", concepto=con, tipo="PUNTOS_IC")
        bono = GastoRecurrente.objects.create(nombre="Bono de ventas", concepto=con, tipo="BONO_VENTAS")
        jerry = GastoRecurrente.objects.create(nombre="Sueldo Gerente General (Jerry)", concepto=con, monto=Decimal("3000"))
        with patch("incentivos.services.calcular_mes", return_value={"trabajador": Trabajador.objects.get(), "pago": Decimal("85.50")}), \
                patch("incentivos.services.bono_ventas", return_value={"filas": [{"trabajador": Trabajador.objects.get(), "total": Decimal("200")}]}):
            generar_propuestas(self.periodo)
        p = PropuestaGastoMensual.objects.get(gasto=pic)
        self.assertEqual(p.monto, Decimal("85.50"))
        self.assertIn("Ana S/ 85.50", p.detalle)
        self.assertIn("estimado", p.detalle)
        self.assertEqual(PropuestaGastoMensual.objects.get(gasto=bono).monto, Decimal("200.00"))
        self.assertEqual(PropuestaGastoMensual.objects.get(gasto=jerry).monto, Decimal("3000"))
