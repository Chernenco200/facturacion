"""
Gastos fijos y comisión de tarjetas → propuestas mensuales (06/12/2026).

Ejecutar:
    python manage.py test contabilidad.test_gastos_recurrentes
"""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from contabilidad.gastos_recurrentes import generar_propuestas, pendientes
from contabilidad.models import (ConceptoOperacion, CuentaContable, GastoRecurrente, PeriodoContable,
                                 PropuestaGastoMensual)
from contabilidad.test_caja_propuestas import cuenta
from core.models import PagoTicket, TicketVenta
from core.test_seguridad import AJUSTES_PRUEBA

HOY = timezone.localdate()


@override_settings(**AJUSTES_PRUEBA)
@patch("incentivos.middleware.dentro_de_horario", return_value=True)
class GastosRecurrentesTests(TestCase):
    def setUp(self):
        self.jefe = User.objects.create_superuser("jefe", password="x")
        self.client.force_login(self.jefe)
        self.periodo = PeriodoContable.objects.create(
            anio=HOY.year, mes=HOY.month, fecha_inicio=HOY.replace(day=1),
            fecha_fin=(HOY.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1))
        self.banco = cuenta("10401", "Banco", CuentaContable.TipoCuenta.ACTIVO)
        cuenta("10101", "Caja", CuentaContable.TipoCuenta.ACTIVO)
        alq = ConceptoOperacion.objects.create(
            codigo="X-ALQ", nombre="Alquiler", cuenta_contable=cuenta("63101", "Alquiler", CuentaContable.TipoCuenta.GASTO))
        pos = ConceptoOperacion.objects.create(
            codigo="X-POS", nombre="Comisión POS", cuenta_contable=cuenta("63116", "POS", CuentaContable.TipoCuenta.GASTO))
        GastoRecurrente.objects.all().delete()
        self.alquiler = GastoRecurrente.objects.create(nombre="Alquiler local", concepto=alq, monto=Decimal("8000"), dia=1)
        self.pos = GastoRecurrente.objects.create(nombre="Comisión POS", concepto=pos, tipo="COMISION_TARJETA",
                                                  tasa=Decimal("4"), medios="TARJETA", dia=28)
        t = TicketVenta.objects.create(numero=1, vendedor="Ana", fecha_emision=HOY, total=Decimal("1500"),
                                       a_cuenta=Decimal("1500"), saldo=0)
        PagoTicket.objects.create(ticket=t, medio_pago="TARJETA", monto=Decimal("1000"))
        PagoTicket.objects.create(ticket=t, medio_pago="YAPE", monto=Decimal("500"))

    def test_genera_una_propuesta_por_mes(self, _):
        generar_propuestas(self.periodo)
        generar_propuestas(self.periodo)
        self.assertEqual(PropuestaGastoMensual.objects.count(), 2)
        self.assertEqual(PropuestaGastoMensual.objects.get(gasto=self.alquiler).monto, Decimal("8000"))

    def test_comision_sobre_tarjeta_y_se_actualiza(self, _):
        p = pendientes(self.periodo)
        com = next(x for x in p if x.gasto == self.pos)
        self.assertEqual(com.monto, Decimal("40.00"))
        t = TicketVenta.objects.get()
        PagoTicket.objects.create(ticket=t, medio_pago="TARJETA", monto=Decimal("500"))
        pendientes(self.periodo)
        self.assertEqual(PropuestaGastoMensual.objects.get(gasto=self.pos).monto, Decimal("60.00"))

    def test_yape_cuando_se_configura(self, _):
        self.pos.medios = "TARJETA,YAPE"
        self.pos.save()
        generar_propuestas(self.periodo)
        self.assertEqual(PropuestaGastoMensual.objects.get(gasto=self.pos).monto, Decimal("60.00"))

    def test_pendientes_y_formulario_prellenado(self, _):
        r = self.client.get(reverse("contabilidad:pendientes_contables") + f"?periodo={self.periodo.pk}")
        self.assertContains(r, "Gastos fijos, sueldos y comisión de tarjetas")
        self.assertContains(r, "Alquiler local")
        prop = PropuestaGastoMensual.objects.get(gasto=self.alquiler)
        r = self.client.get(reverse("contabilidad:registrar_gasto_operacion") + f"?propuesta={prop.pk}")
        self.assertEqual(r.status_code, 200)
        d = r.context["datos"]
        self.assertEqual((d["importe_total"], d["forma_pago"], d["cuenta_pago"]), ("8000.00", "BANCO", str(self.banco.pk)))
        self.assertEqual(d["fecha"], HOY.replace(day=1).isoformat())
        self.assertContains(r, 'name="propuesta_gasto"')

    def test_validar_y_descartar(self, _):
        from contabilidad.models import OperacionContable

        generar_propuestas(self.periodo)
        prop = PropuestaGastoMensual.objects.get(gasto=self.alquiler)
        r = self.client.get(reverse("contabilidad:registrar_gasto_operacion") + f"?propuesta={prop.pk}")
        datos = dict(r.context["datos"], importe_total="7800.00", monto_pagado="7800.00", propuesta_gasto=prop.pk)
        r = self.client.post(reverse("contabilidad:registrar_gasto_operacion"), datos)
        prop.refresh_from_db()
        self.assertEqual(prop.estado, "CONTABILIZADA", r.content.decode()[:3000] if r.status_code == 200 else "")
        self.assertEqual(prop.monto, Decimal("7800.00"))
        self.assertEqual(prop.operacion.importe_total, Decimal("7800.00"))
        self.assertTrue(OperacionContable.objects.filter(pk=prop.operacion_id).exists())
        com = PropuestaGastoMensual.objects.get(gasto=self.pos)
        self.client.post(reverse("contabilidad:descartar_gasto_fijo", args=[com.pk]), {"motivo": "Ya registrado"})
        com.refresh_from_db()
        self.assertEqual(com.estado, "DESCARTADA")
        self.assertEqual(pendientes(self.periodo), [])

    def test_inactivo_no_genera(self, _):
        self.alquiler.activo = False
        self.alquiler.save()
        generar_propuestas(self.periodo)
        self.assertFalse(PropuestaGastoMensual.objects.filter(gasto=self.alquiler).exists())

    def test_sueldo_sale_de_la_cuenta_configurada(self, _):
        from contabilidad.gastos_recurrentes import datos_propuesta

        tarjeta = cuenta("10402", "POS", CuentaContable.TipoCuenta.ACTIVO)
        self.pos.cuenta_pago = tarjeta
        self.pos.save()
        sueldo = GastoRecurrente.objects.create(nombre="Sueldo Ana", concepto=self.alquiler.concepto, monto=0, dia=30,
                                                cuenta_pago=self.banco)
        generar_propuestas(self.periodo)
        cuentas = list(CuentaContable.objects.filter(codigo__in=["10101", "10401", "10402"]))
        com = PropuestaGastoMensual.objects.get(gasto=self.pos)
        self.assertEqual(datos_propuesta(com, cuentas)["cuenta_pago"], str(tarjeta.pk))
        p = PropuestaGastoMensual.objects.get(gasto=sueldo)
        d = datos_propuesta(p, cuentas)
        self.assertEqual((d["cuenta_pago"], d["forma_pago"]), (str(self.banco.pk), "BANCO"))
        self.assertEqual(d["fecha"], self.periodo.fecha_fin.isoformat() if self.periodo.fecha_fin.day <= 30
                         else self.periodo.fecha_inicio.replace(day=30).isoformat())
        r = self.client.get(reverse("contabilidad:pendientes_contables") + f"?periodo={self.periodo.pk}")
        self.assertContains(r, "Falta el monto")
