"""
Gastos recurrentes iniciales (06/12/2026), con montos de referencia del cuadre
diario de setiembre–octubre. Se corrigen al validar cada mes o en el admin.
Solo se crean si existe el concepto contable.
"""
from decimal import Decimal

from django.db import migrations

INICIALES = [
    # nombre, concepto, tipo, monto, tasa, día, forma de pago
    ("Alquiler del local", "ADM-SER-ALQ", "FIJO", "8000", "0", 1, "BANCO"),
    ("Contador externo", "ADM-PRO-CONT", "FIJO", "350", "0", 5, "BANCO"),
    ("Luz", "ADM-SER-BAS", "FIJO", "205", "0", 10, "BANCO"),
    ("Agua", "ADM-SER-BAS", "FIJO", "80", "0", 10, "BANCO"),
    ("Internet y teléfono", "ADM-SER-BAS", "FIJO", "90", "0", 10, "BANCO"),
    ("Comisión de tarjetas (POS)", "COM-POS", "COMISION_TARJETA", "0", "4.60", 28, "BANCO"),
]

# Yape empresa: se crea inactivo; actívalo en el admin si los Yape entran a la cuenta empresa.
YAPE = ("Comisión Yape empresa", "COM-POS", "COMISION_TARJETA", "0", "2.95", 28, "BANCO")


def crear(apps, schema_editor):
    Concepto = apps.get_model("contabilidad", "ConceptoOperacion")
    Gasto = apps.get_model("contabilidad", "GastoRecurrente")
    for nombre, cod, tipo, monto, tasa, dia, forma in INICIALES:
        c = Concepto.objects.filter(codigo=cod).first()
        if c and not Gasto.objects.filter(nombre=nombre).exists():
            Gasto.objects.create(nombre=nombre, concepto=c, tipo=tipo, monto=Decimal(monto), tasa=Decimal(tasa),
                                 dia=dia, forma_pago=forma,
                                 medios="TARJETA",
                                 observacion="Monto de referencia del cuadre set–oct; corrígelo al validar.")
    nombre, cod, tipo, monto, tasa, dia, forma = YAPE
    c = Concepto.objects.filter(codigo=cod).first()
    if c and not Gasto.objects.filter(nombre=nombre).exists():
        Gasto.objects.create(nombre=nombre, concepto=c, tipo=tipo, monto=Decimal(monto), tasa=Decimal(tasa),
                             dia=dia, forma_pago=forma, medios="YAPE", activo=False,
                             observacion="Actívalo solo si cobras con Yape empresa (la tasa depende de tu banco).")


class Migration(migrations.Migration):

    dependencies = [
        ("contabilidad", "0019_gastos_recurrentes"),
    ]

    operations = [
        migrations.RunPython(crear, migrations.RunPython.noop),
    ]
