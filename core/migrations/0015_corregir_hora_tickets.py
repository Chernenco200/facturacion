"""
Corrige la hora de emisión de los tickets guardados con la hora de Chicago.

Hasta esta versión el sistema no tenía TIME_ZONE y Django usaba America/Chicago.
En el horario de invierno de Chicago (noviembre a marzo) esa hora va una hora
atrás de Lima, así que hora_emision quedó una hora menos. Aquí se suma una hora
a los tickets del sistema nuevo emitidos en esos periodos. Las fechas y horas
con zona (órdenes, pagos, marcaciones) no se tocan: estaban bien guardadas.
"""
from datetime import date, datetime, timedelta

from django.db import migrations

SISTEMA_ANTIGUO = 1_000_000_000

# Días con horario de invierno en Chicago (UTC-6) desde que existe el sistema nuevo
PERIODOS_INVIERNO = [
    (date(2024, 11, 3), date(2025, 3, 8)),
    (date(2025, 11, 2), date(2026, 3, 7)),
    (date(2026, 11, 1), date(2027, 3, 13)),
]


def sumar_hora(apps, schema_editor):
    TicketVenta = apps.get_model("core", "TicketVenta")
    for desde, hasta in PERIODOS_INVIERNO:
        qs = TicketVenta.objects.filter(numero__lt=SISTEMA_ANTIGUO, fecha_emision__gte=desde,
                                        fecha_emision__lte=hasta).exclude(hora_emision=None)
        for t in qs.only("id", "fecha_emision", "hora_emision").iterator():
            nueva = datetime.combine(t.fecha_emision, t.hora_emision) + timedelta(hours=1)
            if nueva.date() != t.fecha_emision:  # 23:xx: no se pasa al día siguiente
                continue
            TicketVenta.objects.filter(pk=t.pk).update(hora_emision=nueva.time())


def restar_hora(apps, schema_editor):
    TicketVenta = apps.get_model("core", "TicketVenta")
    for desde, hasta in PERIODOS_INVIERNO:
        qs = TicketVenta.objects.filter(numero__lt=SISTEMA_ANTIGUO, fecha_emision__gte=desde,
                                        fecha_emision__lte=hasta).exclude(hora_emision=None)
        for t in qs.only("id", "fecha_emision", "hora_emision").iterator():
            nueva = datetime.combine(t.fecha_emision, t.hora_emision) - timedelta(hours=1)
            if nueva.date() == t.fecha_emision:
                TicketVenta.objects.filter(pk=t.pk).update(hora_emision=nueva.time())


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0014_toma_inventario"),
    ]

    operations = [
        migrations.RunPython(sumar_hora, restar_hora),
    ]
