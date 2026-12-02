from decimal import Decimal
from datetime import datetime, time

from django.apps import apps
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import (
    Producto,
    KardexMovimiento,
    DetalleCompra,
    DetalleTicketVenta,
    AjusteInventario,
    DetalleAjusteInventario,
)


# ============================================================
# FECHAS DE LOS EVENTOS
# ============================================================

def _con_zona(fecha_dt):
    """
    Con USE_TZ=True Django espera fechas con zona horaria.
    Además, mezclar fechas con y sin zona al ordenar los eventos
    produce TypeError (por ejemplo, si una compra no tiene fecha
    y se usa timezone.now()).
    """

    if settings.USE_TZ and timezone.is_naive(fecha_dt):
        return timezone.make_aware(fecha_dt)

    if not settings.USE_TZ and timezone.is_aware(fecha_dt):
        return timezone.make_naive(fecha_dt)

    return fecha_dt


def _compra_dt(compra):
    """
    Compra.fecha es DateField.

    Se registra al inicio del día para conservar
    la lógica actual del Kardex.
    """

    if getattr(compra, "fecha", None):

        return _con_zona(datetime.combine(
            compra.fecha,
            time(0, 0),
        ))

    return timezone.now()


def inicio_inventario():
    """
    Fecha desde la que cuenta el inventario (settings.INVENTARIO_DESDE).
    Las compras, ventas, devoluciones y ajustes anteriores no entran al Kardex:
    el stock de partida es la toma de inventario inicial.
    """
    valor = getattr(settings, "INVENTARIO_DESDE", None)
    if not valor:
        return None
    if isinstance(valor, str):
        valor = datetime.strptime(valor, "%Y-%m-%d").date()
    return valor


def inicio_inventario_dt():
    fecha = inicio_inventario()
    return _con_zona(datetime.combine(fecha, time(0, 0))) if fecha else None


def _ticket_dt(ticket):
    """
    TicketVenta:
    fecha_emision + hora_emision.
    """

    fecha = getattr(
        ticket,
        "fecha_emision",
        None,
    )

    hora = getattr(
        ticket,
        "hora_emision",
        None,
    )

    if fecha and hora:

        return _con_zona(datetime.combine(
            fecha,
            hora,
        ))

    if fecha:

        return _con_zona(datetime.combine(
            fecha,
            time(12, 0),
        ))

    return timezone.now()


def _nota_credito_dt(nota):
    """
    NotaCredito solo tiene fecha_emision.

    Se ubica al final del día para asegurar que,
    cuando la NC tenga la misma fecha que la venta,
    la salida original ocurra antes del reingreso.
    """

    fecha = getattr(
        nota,
        "fecha_emision",
        None,
    )

    if fecha:

        return _con_zona(datetime.combine(
            fecha,
            time(23, 59, 59),
        ))

    return timezone.now()


# ============================================================
# RECALCULAR KARDEX DE UN PRODUCTO
# ============================================================

@transaction.atomic
def recalcular_kardex_producto(
    producto: Producto,
):

    # ========================================================
    # 0. BLOQUEAR EL PRODUCTO
    #
    # Si dos ventas o compras del mismo producto se registran a la
    # vez, el segundo recálculo espera a que termine el primero.
    # Sin esto, ambos podrían borrar y recrear el kardex al mismo
    # tiempo y dejar movimientos duplicados. El bloqueo dura hasta
    # el final de la transacción (en SQLite no hace nada).
    # ========================================================

    Producto.objects.select_for_update().filter(
        pk=producto.pk
    ).exists()

    # ========================================================
    # 1. BORRAR EL KARDEX CALCULADO ACTUAL
    # ========================================================

    KardexMovimiento.objects.filter(
        producto=producto
    ).delete()

    stock = Decimal("0")
    costo_prom = Decimal("0")

    eventos = []

    # ========================================================
    # 2. ENTRADAS POR COMPRAS
    # ========================================================

    # Import diferido: evita dependencia circular core <-> contabilidad.
    from contabilidad.compras_mercaderia import costo_unitario_sin_igv

    compras = (
        DetalleCompra.objects
        .filter(
            producto=producto
        )
        # Las notas de crédito de proveedor NO son ingresos de
        # mercadería; antes se sumaban al stock por error.
        .exclude(
            compra__tipo_comprobante="NC"
        )
        .select_related(
            "compra",
            "compra__condicion_contable",
        )
    )

    for detalle_compra in compras:

        cantidad = Decimal(
            str(
                detalle_compra.cantidad
                or 0
            )
        )

        # Con factura y crédito fiscal, el costo va sin IGV.
        costo_in = costo_unitario_sin_igv(
            detalle_compra
        )

        fecha_dt = _compra_dt(
            detalle_compra.compra
        )

        eventos.append({
            "tipo": "IN_COMPRA",
            "fecha": fecha_dt,
            "cantidad": cantidad,
            "costo_in": costo_in,
            "compra": detalle_compra.compra,
            "ticket": None,
            "detalle_ticket_id": None,
            "nota_credito": None,
        })

    # ========================================================
    # 3. SALIDAS POR VENTAS
    # ========================================================

    ventas = (
        DetalleTicketVenta.objects
        .filter(
            producto=producto
        )
        .select_related(
            "ticket_numero"
        )
    )

    cantidades_vendidas = {}

    for detalle_venta in ventas:

        cantidad = Decimal(
            str(
                detalle_venta.cantidad
                or 0
            )
        )

        fecha_dt = _ticket_dt(
            detalle_venta.ticket_numero
        )

        cantidades_vendidas[
            detalle_venta.id
        ] = cantidad

        eventos.append({
            "tipo": "OUT_VENTA",
            "fecha": fecha_dt,
            "cantidad": cantidad,
            "costo_in": None,
            "compra": None,
            "ticket": detalle_venta.ticket_numero,
            "detalle_ticket_id": detalle_venta.id,
            "nota_credito": None,
        })

    # ========================================================
    # 4. DEVOLUCIONES POR NOTAS DE CRÉDITO
    #
    # Se usa apps.get_model() para evitar dependencia circular
    # entre core y contabilidad.
    # ========================================================

    DetalleNotaCredito = apps.get_model(
        "contabilidad",
        "DetalleNotaCredito",
    )

    devoluciones = (
        DetalleNotaCredito.objects
        .filter(
            detalle_ticket__producto=producto,
            devuelve_stock=True,
            nota_credito__estado="CONTABILIZADA",
        )
        .select_related(
            "nota_credito",
            "detalle_ticket",
            "detalle_ticket__ticket_numero",
        )
    )

    for detalle_nc in devoluciones:

        cantidad = Decimal(
            str(
                detalle_nc.cantidad
                or 0
            )
        )

        fecha_dt = _nota_credito_dt(
            detalle_nc.nota_credito
        )

        eventos.append({
            "tipo": "IN_DEVOLUCION",
            "fecha": fecha_dt,
            "cantidad": cantidad,
            "costo_in": None,
            "compra": None,
            "ticket": detalle_nc.detalle_ticket.ticket_numero,
            "detalle_ticket_id": detalle_nc.detalle_ticket_id,
            "nota_credito": detalle_nc.nota_credito,
        })

    # ========================================================
    # 4b. AJUSTES DE INVENTARIO (toma física)
    #
    # El ajuste es un documento propio: si se escribiera solo en
    # el Kardex, el siguiente recálculo lo borraría.
    # ========================================================

    ajustes = (
        DetalleAjusteInventario.objects
        .filter(
            producto=producto,
            ajuste__estado=AjusteInventario.Estado.APROBADO,
        )
        .select_related("ajuste")
    )

    for detalle_ajuste in ajustes:

        eventos.append({
            "tipo": (
                "IN_AJUSTE"
                if detalle_ajuste.cantidad > 0
                else "OUT_AJUSTE"
            ),
            "fecha": _con_zona(detalle_ajuste.ajuste.fecha),
            "cantidad": Decimal(abs(detalle_ajuste.cantidad)),
            "costo_in": Decimal(
                str(detalle_ajuste.costo_unitario or 0)
            ),
            "compra": None,
            "ticket": None,
            "detalle_ticket_id": None,
            "nota_credito": None,
            "ajuste": detalle_ajuste.ajuste,
        })

    # ========================================================
    # 5. ORDEN CRONOLÓGICO
    # ========================================================

    eventos.sort(
        key=lambda evento: evento["fecha"]
    )

    # Solo cuenta lo ocurrido desde el inicio del inventario
    inicio = inicio_inventario_dt()
    if inicio:
        eventos = [e for e in eventos if e["fecha"] >= inicio]

    # ========================================================
    # 6. COSTO ORIGINAL DE CADA SALIDA
    #
    # Guardaremos el costo que tenía cada línea de venta
    # en el momento exacto en que salió.
    # ========================================================

    costos_salida = {}

    cantidades_devueltas = {}

    # Devolución de una venta anterior al inicio del inventario: su salida no está
    # en este Kardex, así que reingresa al costo de compra del producto.
    if inicio:
        salidas = {e["detalle_ticket_id"] for e in eventos if e["tipo"] == "OUT_VENTA"}
        for e in eventos:
            if e["tipo"] == "IN_DEVOLUCION" and e["detalle_ticket_id"] not in salidas:
                costos_salida[e["detalle_ticket_id"]] = Decimal(str(producto.precio_compra or 0))

    # ========================================================
    # 7. PROCESAR EVENTOS
    # ========================================================

    for evento in eventos:

        tipo = evento["tipo"]

        fecha_dt = evento["fecha"]

        cantidad = evento["cantidad"]

        if cantidad <= Decimal("0"):

            continue

        # ====================================================
        # ENTRADA POR COMPRA
        # ====================================================

        if tipo == "IN_COMPRA":

            costo_in = evento["costo_in"]

            if costo_in < Decimal("0"):

                raise ValidationError(
                    (
                        f"El producto {producto} tiene "
                        "una compra con costo negativo."
                    )
                )

            nuevo_stock = (
                stock
                + cantidad
            )

            if stock <= Decimal("0"):

                # Sin stock previo (o negativo por ventas sin
                # compra registrada): promediar con unidades que
                # no existen distorsiona el costo. Se toma el
                # costo de esta compra.
                nuevo_costo_prom = costo_in

            else:

                nuevo_costo_prom = (
                    (
                        (
                            stock
                            * costo_prom
                        )
                        +
                        (
                            cantidad
                            * costo_in
                        )
                    )
                    / nuevo_stock
                )

            KardexMovimiento.objects.create(
                producto=producto,
                fecha=fecha_dt,
                tipo="IN",
                cantidad=cantidad,
                costo_unitario=costo_in,
                costo_total=(
                    cantidad
                    * costo_in
                ),
                stock_anterior=stock,
                stock_actual=nuevo_stock,
                costo_promedio=nuevo_costo_prom,
                compra=evento["compra"],
            )

            stock = nuevo_stock

            costo_prom = nuevo_costo_prom

        # ====================================================
        # SALIDA POR VENTA
        # ====================================================

        elif tipo == "OUT_VENTA":

            detalle_ticket_id = (
                evento[
                    "detalle_ticket_id"
                ]
            )

            costo_salida = costo_prom

            # Guardamos el costo histórico real de esta salida.

            costos_salida[
                detalle_ticket_id
            ] = costo_salida

            nuevo_stock = (
                stock
                - cantidad
            )

            KardexMovimiento.objects.create(
                producto=producto,
                fecha=fecha_dt,
                tipo="OUT",
                cantidad=cantidad,
                costo_unitario=costo_salida,
                costo_total=(
                    cantidad
                    * costo_salida
                ),
                stock_anterior=stock,
                stock_actual=nuevo_stock,
                costo_promedio=costo_prom,
                ticket=evento["ticket"],
            )

            stock = nuevo_stock

        # ====================================================
        # ENTRADA POR DEVOLUCIÓN / NOTA DE CRÉDITO
        # ====================================================

        elif tipo == "IN_DEVOLUCION":

            detalle_ticket_id = (
                evento[
                    "detalle_ticket_id"
                ]
            )

            # ------------------------------------------------
            # VALIDAR QUE EXISTA LA VENTA ORIGINAL
            # ------------------------------------------------

            if (
                detalle_ticket_id
                not in costos_salida
            ):

                nota = evento[
                    "nota_credito"
                ]

                raise ValidationError(
                    (
                        f"No se encontró el costo original "
                        f"de salida para la devolución "
                        f"de la nota de crédito "
                        f"{nota.numero:06d}."
                    )
                )

            costo_original = (
                costos_salida[
                    detalle_ticket_id
                ]
            )

            # ------------------------------------------------
            # CONTROLAR DEVOLUCIONES ACUMULADAS
            #
            # Evita devolver mediante varias NC una cantidad
            # superior a la cantidad vendida.
            # ------------------------------------------------

            cantidad_vendida = (
                cantidades_vendidas.get(
                    detalle_ticket_id,
                    Decimal("0"),
                )
            )

            ya_devuelto = (
                cantidades_devueltas.get(
                    detalle_ticket_id,
                    Decimal("0"),
                )
            )

            total_devuelto = (
                ya_devuelto
                + cantidad
            )

            if (
                total_devuelto
                > cantidad_vendida
            ):

                nota = evento[
                    "nota_credito"
                ]

                raise ValidationError(
                    (
                        f"La nota de crédito "
                        f"{nota.numero:06d} produciría "
                        f"una devolución acumulada de "
                        f"{total_devuelto} unidades, "
                        f"pero solo se vendieron "
                        f"{cantidad_vendida}."
                    )
                )

            cantidades_devueltas[
                detalle_ticket_id
            ] = total_devuelto

            # ------------------------------------------------
            # REINGRESO AL INVENTARIO
            #
            # Se utiliza el costo ORIGINAL de la salida.
            # ------------------------------------------------

            nuevo_stock = (
                stock
                + cantidad
            )

            nuevo_costo_prom = (
                (
                    (
                        stock
                        * costo_prom
                    )
                    +
                    (
                        cantidad
                        * costo_original
                    )
                )
                / nuevo_stock
                if nuevo_stock > 0
                else Decimal("0")
            )

            KardexMovimiento.objects.create(
                producto=producto,
                fecha=fecha_dt,
                tipo="IN",
                cantidad=cantidad,
                costo_unitario=costo_original,
                costo_total=(
                    cantidad
                    * costo_original
                ),
                stock_anterior=stock,
                stock_actual=nuevo_stock,
                costo_promedio=nuevo_costo_prom,

                # No usamos compra porque es devolución.
                compra=None,

                # Conservamos el ticket original como referencia.
                ticket=evento["ticket"],
            )

            stock = nuevo_stock

            costo_prom = nuevo_costo_prom

        # ====================================================
        # SOBRANTE DE INVENTARIO
        #
        # Entra al costo promedio vigente, así el promedio no
        # cambia y no se alteran los costos de ventas futuras.
        # Si no hay costo previo, usa el registrado en el ajuste.
        # ====================================================

        elif tipo == "IN_AJUSTE":

            costo_in = (
                costo_prom
                if costo_prom > Decimal("0")
                else evento["costo_in"]
            )

            nuevo_stock = (
                stock
                + cantidad
            )

            if stock <= Decimal("0"):
                nuevo_costo_prom = costo_in
            else:
                nuevo_costo_prom = (
                    (stock * costo_prom) + (cantidad * costo_in)
                ) / nuevo_stock

            KardexMovimiento.objects.create(
                producto=producto,
                fecha=fecha_dt,
                tipo="IN",
                cantidad=cantidad,
                costo_unitario=costo_in,
                costo_total=cantidad * costo_in,
                stock_anterior=stock,
                stock_actual=nuevo_stock,
                costo_promedio=nuevo_costo_prom,
                ajuste=evento["ajuste"],
            )

            stock = nuevo_stock

            costo_prom = nuevo_costo_prom

        # ====================================================
        # FALTANTE DE INVENTARIO (sale al costo promedio)
        # ====================================================

        elif tipo == "OUT_AJUSTE":

            nuevo_stock = (
                stock
                - cantidad
            )

            KardexMovimiento.objects.create(
                producto=producto,
                fecha=fecha_dt,
                tipo="OUT",
                cantidad=cantidad,
                costo_unitario=costo_prom,
                costo_total=cantidad * costo_prom,
                stock_anterior=stock,
                stock_actual=nuevo_stock,
                costo_promedio=costo_prom,
                ajuste=evento["ajuste"],
            )

            stock = nuevo_stock

    # ========================================================
    # 8. SINCRONIZAR STOCK DEL PRODUCTO
    # ========================================================

    producto.stock = int(
        stock
    )

    campos = ["stock"]

    # Contabilidad usa producto.costo_promedio como respaldo
    # cuando no encuentra el Kardex de una venta; aquí se
    # mantiene al día si es un campo de la tabla.
    if any(
        campo.name == "costo_promedio"
        and getattr(campo, "concrete", False)
        for campo in producto._meta.get_fields()
    ):
        producto.costo_promedio = costo_prom
        campos.append("costo_promedio")

    producto.save(
        update_fields=campos,
    )


# ============================================================
# RECALCULAR TODO EL KARDEX
# ============================================================

def recalcular_kardex_todo():

    for producto in Producto.objects.all():

        recalcular_kardex_producto(
            producto
        )
