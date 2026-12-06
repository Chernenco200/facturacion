"""
Movimientos manuales de caja → propuesta contable (06/12/2026).

Ejecutar:
    python manage.py test contabilidad.test_caja_propuestas
"""
from datetime import date, timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from contabilidad.caja_propuestas import concepto_sugerido, movimientos_por_validar, vincular
from contabilidad.models import AsientoContable, ConceptoOperacion, CuentaContable, PeriodoContable
from core.models import CajaDia, MovimientoCaja
from core.test_seguridad import AJUSTES_PRUEBA

HOY = timezone.localdate()


def cuenta(codigo, nombre, tipo):
    c, _ = CuentaContable.objects.get_or_create(codigo=codigo, defaults=dict(nombre=nombre, tipo=tipo))
    if not c.acepta_movimientos or not c.activo:
        c.acepta_movimientos = True
        c.activo = True
        c.save()
    return c


@override_settings(**AJUSTES_PRUEBA, INVENTARIO_DESDE=(HOY - timedelta(days=40)).isoformat())
@patch("incentivos.middleware.dentro_de_horario", return_value=True)
class CajaPropuestasTests(TestCase):
    def setUp(self):
        self.jefe = User.objects.create_superuser("jefe", password="x")
        self.client.force_login(self.jefe)
        self.periodo = PeriodoContable.objects.create(anio=HOY.year, mes=HOY.month, fecha_inicio=HOY.replace(day=1),
                                                      fecha_fin=(HOY.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1))
        self.caja = CajaDia.objects.create(fecha=HOY)
        self.mov = MovimientoCaja.objects.create(caja=self.caja, tipo="OUT", medio_pago="EFECTIVO", categoria="GASTO",
                                                 descripcion="Taxi para recoger lunas", monto=Decimal("15"))
        MovimientoCaja.objects.create(caja=self.caja, tipo="IN", medio_pago="YAPE", categoria="VENTA",
                                      descripcion="desde ticket", monto=Decimal("80"), fuente="TICKET")
        gasto = cuenta("63111", "Transporte de carga", CuentaContable.TipoCuenta.GASTO)
        cuenta("10101", "Caja", CuentaContable.TipoCuenta.ACTIVO)
        self.concepto = ConceptoOperacion.objects.create(codigo="MOV-01", nombre="Movilidad local", cuenta_contable=gasto)

    def test_solo_movimientos_manuales_pendientes(self, _):
        self.assertEqual(list(movimientos_por_validar(self.periodo)), [self.mov])

    def test_concepto_sugerido(self, _):
        self.assertEqual(concepto_sugerido(self.mov, [self.concepto]), self.concepto)

    def test_pendientes_y_propuesta_prellenada(self, _):
        from django.urls import reverse

        r = self.client.get(reverse("contabilidad:pendientes_contables") + f"?periodo={self.periodo.pk}")
        self.assertContains(r, "Taxi para recoger lunas")
        self.assertContains(r, "Validar como gasto")
        r = self.client.get(reverse("contabilidad:registrar_gasto_operacion") + f"?movimiento={self.mov.pk}")
        self.assertEqual(r.status_code, 200)
        d = r.context["datos"]
        self.assertEqual((d["importe_total"], d["forma_pago"], d["concepto"]), ("15.00", "EFECTIVO", str(self.concepto.pk)))
        self.assertContains(r, 'name="movimiento_caja"')
        self.assertContains(r, 'value="Movilidad local"')

    def test_no_contable(self, _):
        from django.urls import reverse

        self.client.post(reverse("contabilidad:caja_no_contable", args=[self.mov.pk]), {"motivo": "Retiro al banco"})
        self.mov.refresh_from_db()
        self.assertEqual(self.mov.estado_contable, "NO_CONTABLE")
        self.assertIn("Retiro al banco", self.mov.nota_contable)
        self.assertFalse(movimientos_por_validar(self.periodo).exists())

    def test_contabilizado_no_se_borra_en_caja(self, _):
        vincular(self.mov.pk, None)
        self.mov.refresh_from_db()
        self.assertEqual(self.mov.estado_contable, "CONTABILIZADO")
        self.client.post(f"/caja/movimiento/{self.mov.pk}/eliminar/")
        self.assertTrue(MovimientoCaja.objects.filter(pk=self.mov.pk).exists())

    def test_anteriores_al_inicio_no_aparecen(self, _):
        vieja = CajaDia.objects.create(fecha=HOY - timedelta(days=60))
        MovimientoCaja.objects.create(caja=vieja, tipo="OUT", monto=Decimal("5"), descripcion="viejo")
        self.assertEqual(movimientos_por_validar().count(), 1)


@override_settings(INVENTARIO_DESDE=HOY.replace(day=1).isoformat())
class AsientoAperturaTests(TestCase):
    def test_asiento_de_apertura_del_stock_restaurado(self):
        import tempfile
        from pathlib import Path

        from core.models import Producto

        cuenta("20101", "Mercaderías - monturas", CuentaContable.TipoCuenta.ACTIVO)
        cuenta("50101", "Capital", CuentaContable.TipoCuenta.PATRIMONIO)
        PeriodoContable.objects.get_or_create(anio=HOY.year, mes=HOY.month, defaults=dict(
            fecha_inicio=HOY.replace(day=1), fecha_fin=(HOY.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)))
        a = Producto.objects.create(cod="9101", tipo="Monturas oftálmicas", descripcion="A", precio_venta=120, precio_compra=Decimal("20"))
        Producto.objects.create(cod="9102", tipo="Monturas oftálmicas", descripcion="B", precio_venta=500)
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "s.csv"
            f.write_text("9101;2;0\n9102;1;0\n", encoding="utf-8")
            with patch("core.management.commands.restaurar_stock.ARCHIVO", f):
                call_command("restaurar_stock", "--confirmar", stdout=StringIO())
                out = StringIO()
                call_command("restaurar_stock", "--asiento", stdout=out)
                self.assertIn("S/ 40.00", out.getvalue())
                b = Producto.objects.get(cod="9102")
                b.precio_compra = Decimal("200")
                b.save()
                out = StringIO()
                call_command("restaurar_stock", "--costos", stdout=out)
                self.assertIn("rehecho", out.getvalue())
                self.assertIn("S/ 240.00", out.getvalue())
        vivos = AsientoContable.objects.exclude(estado=AsientoContable.Estado.ANULADO)
        self.assertEqual(vivos.count(), 1)
        self.assertEqual(vivos.get().tipo, AsientoContable.TipoAsiento.APERTURA)
