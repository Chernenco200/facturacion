"""Nueva tarea mensual: fotos de los medidores de luz (01/12/2026)."""
from decimal import Decimal

from django.db import migrations


def crear_tipo(apps, schema_editor):
    TipoTarea = apps.get_model("incentivos", "TipoTarea")
    TipoTarea.objects.update_or_create(
        codigo="MED",
        defaults=dict(nombre="Fotos de los medidores de luz (una vez al mes)", puntos=Decimal("3"),
                      minutos_estandar=10, prioridad=5, requiere_aprobacion=True, activo=True),
    )


def borrar_tipo(apps, schema_editor):
    apps.get_model("incentivos", "TipoTarea").objects.filter(codigo="MED", tareas__isnull=True).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("incentivos", "0006_tolerancia_por_trabajador"),
    ]

    operations = [
        migrations.RunPython(crear_tipo, borrar_tipo),
    ]
