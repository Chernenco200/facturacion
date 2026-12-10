"""09/12/2026: revisar monturas (biselador), limpiar vitrinas (martes y viernes);
FOTO deja la cola (el trabajador escoge la montura)."""
from decimal import Decimal

from django.db import migrations


def crear(apps, schema_editor):
    TipoTarea = apps.get_model("incentivos", "TipoTarea")
    Tarea = apps.get_model("incentivos", "Tarea")
    TipoTarea.objects.update_or_create(
        codigo="REV",
        defaults=dict(nombre="Revisar el estado de las monturas (una vez al mes)", puntos=Decimal("5"),
                      minutos_estandar=60, prioridad=5, requiere_aprobacion=True, activo=True),
    )
    TipoTarea.objects.update_or_create(
        codigo="LIMP",
        defaults=dict(nombre="Limpiar monturas y vitrinas (martes y viernes)", puntos=Decimal("1"),
                      minutos_estandar=20, prioridad=8, requiere_aprobacion=False, activo=True),
    )
    # Las tareas de fotos que esperaban en la cola ya no se usan: cada uno escoge la montura.
    Tarea.objects.filter(tipo__codigo="FOTO", estado="PENDIENTE", inicio__isnull=True).delete()


def borrar(apps, schema_editor):
    apps.get_model("incentivos", "TipoTarea").objects.filter(codigo__in=["REV", "LIMP"], tareas__isnull=True).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("incentivos", "0010_horas_extra_y_tareas"),
    ]

    operations = [
        migrations.RunPython(crear, borrar),
    ]
