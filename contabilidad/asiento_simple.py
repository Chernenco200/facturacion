"""Asiento de dos líneas (Debe / Haber) ya contabilizado. Lo usan caja y pagos de impuestos."""
from django.core.exceptions import ValidationError
from django.db import transaction

from .models import AsientoContable, CuentaContable, DetalleAsiento, PeriodoContable


def cuenta(codigo):
    c = CuentaContable.objects.filter(codigo=codigo).first()
    if not c:
        raise ValidationError(f"La cuenta {codigo} no existe en el plan contable.")
    if not c.activo or not c.acepta_movimientos:
        raise ValidationError(f"La cuenta {codigo} no acepta movimientos.")
    return c


@transaction.atomic
def crear(fecha, glosa, cuenta_debe, cuenta_haber, monto, origen, origen_id=None, referencia=""):
    from .services import contabilizar_asiento, ultimo_numero_asiento

    if monto is None or monto <= 0:
        raise ValidationError("El monto debe ser mayor que cero.")
    debe, haber = cuenta(cuenta_debe), cuenta(cuenta_haber)
    if debe.pk == haber.pk:
        raise ValidationError("La cuenta elegida es la misma de donde sale o entra el dinero.")
    periodo = PeriodoContable.objects.filter(fecha_inicio__lte=fecha, fecha_fin__gte=fecha).first()
    if not periodo:
        raise ValidationError(f"No existe el período contable de {fecha:%m/%Y}.")
    if periodo.estado == PeriodoContable.Estado.CERRADO:
        raise ValidationError(f"El período {periodo} está cerrado.")
    asiento = AsientoContable.objects.create(
        numero=(ultimo_numero_asiento(periodo) or 0) + 1, fecha=fecha, periodo=periodo,
        tipo=AsientoContable.TipoAsiento.MANUAL, glosa=glosa[:255], estado=AsientoContable.Estado.BORRADOR,
        origen=origen, origen_id=origen_id,
    )
    DetalleAsiento.objects.create(asiento=asiento, secuencia=1, cuenta=debe, descripcion=glosa[:300],
                                  debe=monto, haber=0, referencia=referencia[:50])
    DetalleAsiento.objects.create(asiento=asiento, secuencia=2, cuenta=haber, descripcion=glosa[:300],
                                  debe=0, haber=monto, referencia=referencia[:50])
    contabilizar_asiento(asiento)
    return asiento


@transaction.atomic
def anular(asiento):
    asiento.estado = AsientoContable.Estado.ANULADO
    asiento.save(update_fields=["estado", "actualizado_en"])
