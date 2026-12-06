"""
"Gise" y "Gisela" son la misma vendedora (06/12/2026). Se unifica el nombre en
los tickets y en su ficha de Puntos IC, para que reportes, dashboard y la venta
mínima de Puntos IC la cuenten como una sola persona.
"""
from django.db import migrations

ANTES, AHORA = "Gise", "Gisela"


def unificar(apps, schema_editor):
    apps.get_model("core", "TicketVenta").objects.filter(vendedor__iexact=ANTES).update(vendedor=AHORA)
    apps.get_model("incentivos", "Trabajador").objects.filter(nombre_vendedor__iexact=ANTES).update(
        nombre_vendedor=AHORA)


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0015_corregir_hora_tickets"),
        ("incentivos", "0009_inventario_con_lectora"),
    ]

    operations = [
        migrations.RunPython(unificar, migrations.RunPython.noop),
    ]
