"""
Propuestas mensuales de gastos fijos y de la comisión de tarjetas.

Al abrir Contabilidad › Pendientes de un período, cada gasto recurrente activo
genera (una vez) su propuesta del mes:
  - Gasto fijo: el monto de referencia de la plantilla.
  - Comisión de tarjetas: tasa × lo cobrado con tarjeta en el período (se
    recalcula mientras siga pendiente).
"Validar" abre el registro de gasto con los datos puestos; se corrige el monto
con el recibo o el estado de cuenta y al guardar queda contabilizada.
"""
import calendar
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Sum

from .models import GastoRecurrente, OperacionContable, PropuestaGastoMensual

CUENTA_BANCO = "10401"
CUENTA_CAJA = "10101"


def cobros_tarjeta(periodo, medios=("TARJETA",)):
    from core.models import PagoTicket
    return (PagoTicket.objects.filter(medio_pago__in=medios, fecha_hora__date__gte=periodo.fecha_inicio,
                                      fecha_hora__date__lte=periodo.fecha_fin)
            .aggregate(s=Sum("monto"))["s"] or Decimal("0"))


def _incentivos(periodo, campo):
    """Puntos IC (campo "pago") o bono de ventas ("bono_ventas") del mes: del cierre o estimado."""
    from incentivos import services as S
    from incentivos.models import CierreMensual

    mes = periodo.fecha_inicio
    cierres = list(CierreMensual.objects.filter(periodo=mes).select_related("usuario"))
    if cierres:
        filas = [(c.usuario.get_full_name() or c.usuario.username, getattr(c, campo)) for c in cierres]
        origen = "cierre de Puntos IC"
    elif campo == "pago":
        filas = [(f["trabajador"].nombre_vendedor, f["pago"]) for f in (S.calcular_mes(t, mes) for t in S.trabajadores())]
        origen = "estimado, el mes de Puntos IC aún no se cierra"
    else:
        filas = [(f["trabajador"].nombre_vendedor, f["total"]) for f in S.bono_ventas(mes)["filas"]]
        origen = "estimado, el mes de Puntos IC aún no se cierra"
    total = sum((Decimal(v or 0) for _, v in filas), Decimal("0")).quantize(Decimal("0.01"))
    detalle = ", ".join(f"{n} S/ {Decimal(v or 0):,.2f}" for n, v in filas if v)
    return total, f"{detalle or 'Sin montos'} ({origen})"


def _monto(gasto, periodo):
    if gasto.tipo == GastoRecurrente.Tipo.PUNTOS_IC:
        return _incentivos(periodo, "pago")
    if gasto.tipo == GastoRecurrente.Tipo.BONO_VENTAS:
        return _incentivos(periodo, "bono_ventas")
    if gasto.tipo == GastoRecurrente.Tipo.COMISION_TARJETA:
        medios = [m.strip().upper() for m in (gasto.medios or "TARJETA").split(",") if m.strip()]
        base = cobros_tarjeta(periodo, medios)
        monto = (base * gasto.tasa / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return monto, (f"{gasto.tasa}% de S/ {base:,.2f} cobrados con {', '.join(m.lower() for m in medios)}"
                       " (verifica con el estado de cuenta)")
    return gasto.monto, gasto.observacion or "Monto de referencia"


def generar_propuestas(periodo):
    for g in GastoRecurrente.objects.filter(activo=True).select_related("concepto", "cuenta_pago"):
        monto, detalle = _monto(g, periodo)
        p, creada = PropuestaGastoMensual.objects.get_or_create(
            gasto=g, periodo=periodo, defaults={"monto": monto, "detalle": detalle[:255]})
        if not creada and p.estado == PropuestaGastoMensual.Estado.PENDIENTE and g.tipo != GastoRecurrente.Tipo.FIJO:
            if p.monto != monto or p.detalle != detalle[:255]:
                p.monto, p.detalle = monto, detalle[:255]
                p.save(update_fields=["monto", "detalle"])


def pendientes(periodo):
    generar_propuestas(periodo)
    props = list(PropuestaGastoMensual.objects.filter(periodo=periodo, estado=PropuestaGastoMensual.Estado.PENDIENTE)
                 .select_related("gasto", "gasto__concepto", "gasto__cuenta_pago"))
    # Para no registrar dos veces: lo ya contabilizado en el mes con el mismo concepto
    for p in props:
        p.ya_registrado = (OperacionContable.objects
                           .filter(concepto=p.gasto.concepto, fecha__gte=periodo.fecha_inicio, fecha__lte=periodo.fecha_fin)
                           .exclude(estado="ANULADA").aggregate(s=Sum("importe_total"))["s"] or Decimal("0"))
    return props


def fecha_de(propuesta):
    per = propuesta.periodo
    ultimo = calendar.monthrange(per.fecha_inicio.year, per.fecha_inicio.month)[1]
    return date(per.fecha_inicio.year, per.fecha_inicio.month, min(max(propuesta.gasto.dia, 1), ultimo))


def datos_propuesta(propuesta, cuentas_pago):
    g = propuesta.gasto
    if g.cuenta_pago_id:
        codigo = g.cuenta_pago.codigo
    else:
        codigo = CUENTA_CAJA if g.forma_pago == "EFECTIVO" else CUENTA_BANCO
    cuenta = next((c for c in cuentas_pago if c.codigo == codigo), None)
    f = fecha_de(propuesta).isoformat()
    return {
        "fecha": f,
        "concepto": str(g.concepto_id),
        "descripcion": f"{g.nombre} – {propuesta.periodo.fecha_inicio:%m/%Y}",
        "importe_total": f"{propuesta.monto:.2f}",
        "forma_pago": "EFECTIVO" if codigo == CUENTA_CAJA else "BANCO",
        "monto_pagado": f"{propuesta.monto:.2f}",
        "fecha_pago": f,
        "cuenta_pago": str(cuenta.id) if cuenta else "",
        "observacion": propuesta.detalle,
    }


def vincular(propuesta_id, operacion):
    PropuestaGastoMensual.objects.filter(pk=propuesta_id, estado=PropuestaGastoMensual.Estado.PENDIENTE).update(
        estado=PropuestaGastoMensual.Estado.CONTABILIZADA, operacion=operacion, monto=operacion.importe_total)


def descartar(propuesta, motivo):
    propuesta.estado = PropuestaGastoMensual.Estado.DESCARTADA
    propuesta.motivo = motivo[:255]
    propuesta.save(update_fields=["estado", "motivo"])
