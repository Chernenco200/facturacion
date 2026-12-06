"""
Movimientos manuales de caja → propuesta contable para validar.

Cada egreso o ingreso registrado a mano en Caja (no los de tickets ni compras)
aparece en Contabilidad › Pendientes. Desde ahí:
  - "Validar como gasto" abre el registro de gasto con los datos ya puestos
    (fecha, descripción, monto, forma y cuenta de pago, concepto sugerido).
    Al guardarlo, el movimiento queda "Contabilizado" y enlazado a la operación.
  - "No es contable" lo descarta con un motivo (p. ej. retiro de efectivo
    al banco, cambio de sencillo, error que se corrigió en caja).
Solo cuentan los movimientos desde settings.INVENTARIO_DESDE (inicio de la
contabilidad).
"""
import re

from django.conf import settings

from core.models import MovimientoCaja

CUENTA_POR_MEDIO = {"EFECTIVO": "10101"}       # el resto: banco (Yape, tarjeta, transferencia)
CUENTA_BANCO = "10401"

# palabra en la descripción del movimiento → palabras a buscar en el nombre del concepto
SUGERENCIAS = [
    (r"movilid|taxi|pasaje|motoriz|env[ií]o|delivery", ["movilidad", "transporte", "envío", "envio"]),
    (r"refriger|almuerzo|comida|pollo|caf[eé]|gaseosa|galleta", ["refrigerio", "alimentación", "alimentacion"]),
    (r"luz|electric", ["luz", "energía", "energia", "electricidad"]),
    (r"agua", ["agua"]),
    (r"internet|tel[eé]fono|celular|recarga", ["internet", "teléfono", "telefono"]),
    (r"alquiler", ["alquiler"]),
    (r"limpieza|detergente|lej[ií]a", ["limpieza"]),
    (r"papel|[uú]tiles|lapicer|grapa|impresi", ["útiles", "utiles", "oficina"]),
    (r"bisel", ["bisel", "servicio de terceros", "taller"]),
    (r"medida|optom", ["optometr", "medida", "honorario"]),
    (r"publicidad|facebook|meta|anuncio", ["publicidad", "marketing"]),
    (r"sueldo|adelanto|propina|bono|planilla", ["remuneraci", "sueldo", "planilla"]),
    (r"tornillo|tope|plaqueta|pa[ñn]o|estuche|l[ií]quido|ferreter|herramient", ["insumo", "suministro", "taller"]),
    (r"manten|reparaci", ["mantenimiento", "reparación", "reparacion"]),
]


def inicio_contabilidad():
    from core.kardex import inicio_inventario
    return inicio_inventario()


def movimientos_por_validar(periodo=None):
    qs = (MovimientoCaja.objects.filter(fuente="MANUAL", estado_contable="PENDIENTE")
          .select_related("caja").order_by("caja__fecha", "fecha_hora"))
    desde = inicio_contabilidad()
    if desde:
        qs = qs.filter(caja__fecha__gte=desde)
    if periodo is not None:
        qs = qs.filter(caja__fecha__gte=periodo.fecha_inicio, caja__fecha__lte=periodo.fecha_fin)
    return qs


def concepto_sugerido(movimiento, conceptos):
    texto = (movimiento.descripcion or "").lower()
    for patron, claves in SUGERENCIAS:
        if re.search(patron, texto):
            for c in conceptos:
                nombre = c.nombre.lower()
                if any(k in nombre for k in claves):
                    return c
    return None


def datos_propuesta(movimiento, conceptos, cuentas_pago):
    """Valores para el formulario de registrar gasto, a partir del movimiento de caja."""
    codigo = CUENTA_POR_MEDIO.get(movimiento.medio_pago, CUENTA_BANCO)
    cuenta = next((c for c in cuentas_pago if c.codigo == codigo), None)
    concepto = concepto_sugerido(movimiento, conceptos)
    fecha = movimiento.caja.fecha.isoformat()
    return {
        "fecha": fecha,
        "concepto": str(concepto.id) if concepto else "",
        "descripcion": (movimiento.descripcion or "").strip()[:200] or f"Egreso de caja {movimiento.caja.fecha:%d/%m}",
        "importe_total": f"{movimiento.monto:.2f}",
        "forma_pago": "EFECTIVO" if movimiento.medio_pago == "EFECTIVO" else "BANCO",
        "monto_pagado": f"{movimiento.monto:.2f}",
        "fecha_pago": fecha,
        "cuenta_pago": str(cuenta.id) if cuenta else "",
        "observacion": f"Movimiento de caja #{movimiento.pk} ({movimiento.get_medio_pago_display()})",
    }, concepto


def vincular(movimiento_id, operacion):
    MovimientoCaja.objects.filter(pk=movimiento_id, estado_contable="PENDIENTE").update(
        estado_contable="CONTABILIZADO", operacion_contable=operacion)


def marcar_no_contable(movimiento, motivo, usuario=None):
    quien = getattr(usuario, "username", "") if usuario else ""
    movimiento.estado_contable = "NO_CONTABLE"
    movimiento.nota_contable = (f"{motivo.strip()} ({quien})" if quien else motivo.strip())[:255]
    movimiento.save(update_fields=["estado_contable", "nota_contable"])
