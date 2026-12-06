"""
06/12/2026:
- Cuenta de pago de cada gasto recurrente: la comisión de tarjetas sale de 10402
  (donde el sistema registra los cobros con tarjeta); la de Yape y los sueldos,
  de 10401 (donde se registran los cobros por Yape y transferencias).
- Un sueldo mensual por cada trabajador activo, con monto 0 para completar en
  Admin › Gastos recurrentes (los sueldos se pagan por Yape, por adelantado).
"""
from django.db import migrations

YAPE = "10401"
TARJETA = "10402"


def aplicar(apps, schema_editor):
    Cuenta = apps.get_model("contabilidad", "CuentaContable")
    Concepto = apps.get_model("contabilidad", "ConceptoOperacion")
    Gasto = apps.get_model("contabilidad", "GastoRecurrente")
    Trabajador = apps.get_model("incentivos", "Trabajador")

    cuentas = {c.codigo: c for c in Cuenta.objects.filter(codigo__in=[YAPE, TARJETA])}
    for g in Gasto.objects.filter(cuenta_pago__isnull=True):
        if g.tipo == "COMISION_TARJETA":
            codigo = YAPE if "YAPE" in (g.medios or "").upper() else TARJETA
        else:
            codigo = YAPE
        if codigo in cuentas:
            g.cuenta_pago = cuentas[codigo]
            g.save(update_fields=["cuenta_pago"])

    ventas = Concepto.objects.filter(codigo="COM-PER-SUELDO").first()
    taller = Concepto.objects.filter(codigo="TAL-PER-BIS").first() or ventas
    if not ventas:
        return
    for t in Trabajador.objects.filter(usuario__is_active=True).select_related("usuario"):
        nombre = f"Sueldo {t.nombre_vendedor or t.usuario.username}"
        if Gasto.objects.filter(nombre=nombre).exists():
            continue
        Gasto.objects.create(
            nombre=nombre, tipo="FIJO", concepto=taller if t.es_biselador else ventas, monto=0, dia=30,
            forma_pago="BANCO", cuenta_pago=cuentas.get(YAPE), medios="",
            observacion="Sueldo del mes pagado por Yape (adelantos incluidos). Pon el monto en Admin › Gastos recurrentes.")


class Migration(migrations.Migration):

    dependencies = [
        ("contabilidad", "0021_gasto_cuenta_pago"),
        ("incentivos", "0009_inventario_con_lectora"),
    ]

    operations = [
        migrations.RunPython(aplicar, migrations.RunPython.noop),
    ]
