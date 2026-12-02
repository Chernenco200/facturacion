"""
El inventario de Puntos IC se hace escaneando monturas en el módulo Inventario
(02/12/2026). Se renombra el tipo de tarea y se retiran los conteos por exhibidor
que quedaron pendientes.
"""
from django.db import migrations


def adelante(apps, schema_editor):
    TipoTarea = apps.get_model("incentivos", "TipoTarea")
    Tarea = apps.get_model("incentivos", "Tarea")
    TipoTarea.objects.filter(codigo="INV").update(
        nombre="Inventario con lectora (por montura escaneada)", requiere_aprobacion=False)
    Tarea.objects.filter(tipo__codigo="INV", estado="PENDIENTE").delete()


def atras(apps, schema_editor):
    apps.get_model("incentivos", "TipoTarea").objects.filter(codigo="INV").update(
        nombre="Conteo de exhibidor (por unidad sin diferencia)", requiere_aprobacion=True)


class Migration(migrations.Migration):

    dependencies = [
        ("incentivos", "0008_turno_unico"),
    ]

    operations = [
        migrations.RunPython(adelante, atras),
    ]
