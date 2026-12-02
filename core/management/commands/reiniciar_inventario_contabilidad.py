"""
Reinicia la contabilidad y el inventario para empezar desde settings.INVENTARIO_DESDE.

    python manage.py reiniciar_inventario_contabilidad              # solo muestra qué se borraría
    python manage.py reiniciar_inventario_contabilidad --confirmar  # lo hace

Antes, saca un respaldo:  heroku pg:backups:capture

BORRA
  Contabilidad: asientos, periodos, propuestas y costos de venta, compras directas,
  servicios de terceros, operaciones y sus pagos, notas de crédito, compras de mercadería,
  pagos a proveedores y terceros.
  Inventario: compras y sus detalles, Kardex, ajustes de inventario y tomas que no estén
  en conteo. El stock y el costo promedio de todos los productos quedan en cero.

CONSERVA
  Ventas (tickets), pagos de clientes, caja, clientes, productos y su costo de compra,
  proveedores, terceros, plan de cuentas, conceptos, centros de costo y ventas anuladas.

DESPUÉS
  - Recalcula el Kardex de todos los productos desde INVENTARIO_DESDE (solo cuentan las
    ventas desde esa fecha; el stock de partida lo da la toma de inventario inicial).
  - Crea el periodo contable del mes de INVENTARIO_DESDE.
  - Vuelve a contabilizar las ventas desde INVENTARIO_DESDE (ingreso, cobros y propuesta
    de costo).
  - Si hay una toma en conteo, la marca como toma inicial.
"""
import calendar

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.kardex import inicio_inventario, recalcular_kardex_producto

BORRAR_CONTABILIDAD = [
    # en este orden por las relaciones protegidas
    "PagoProveedor",
    "CompraDirectaVenta",
    "PagoTercero",
    "PagoOperacionContable",
    "OperacionContable",
    "DetalleNotaCredito",
    "NotaCredito",
    "CompraMercaderia",
    "ServicioTerceroVenta",
    "DetallePropuestaCostoVenta",
    "PropuestaCostoVenta",
    "DetalleAsiento",
    "AsientoContable",
    "PeriodoContable",
]


class Command(BaseCommand):
    help = "Borra la contabilidad y el inventario para empezar desde INVENTARIO_DESDE."

    def add_arguments(self, parser):
        parser.add_argument("--confirmar", action="store_true", help="Hacer el borrado (sin esto solo informa).")

    def handle(self, *args, confirmar=False, **opts):
        desde = inicio_inventario()
        if not desde:
            raise CommandError("Falta INVENTARIO_DESDE en settings.")
        m = lambda app, nombre: apps.get_model(app, nombre)  # noqa: E731
        Toma = m("core", "TomaInventario")

        borrar = [(f"contabilidad.{n}", m("contabilidad", n).objects.all()) for n in BORRAR_CONTABILIDAD]
        borrar += [
            ("core.DetalleAjusteInventario", m("core", "DetalleAjusteInventario").objects.all()),
            ("core.AjusteInventario", m("core", "AjusteInventario").objects.all()),
            ("core.TomaInventario (no en conteo)", Toma.objects.exclude(estado=Toma.Estado.EN_CONTEO)),
            ("core.KardexMovimiento", m("core", "KardexMovimiento").objects.all()),
            ("core.DetalleCompra", m("core", "DetalleCompra").objects.all()),
            ("core.Compra", m("core", "Compra").objects.all()),
        ]
        Producto = m("core", "Producto")
        Ticket = m("core", "TicketVenta")
        tickets = Ticket.objects.filter(numero__lt=1_000_000_000, fecha_emision__gte=desde).order_by("fecha_emision", "id")
        abierta = Toma.objects.filter(estado=Toma.Estado.EN_CONTEO).first()

        self.stdout.write(f"Inicio del inventario y la contabilidad: {desde:%d/%m/%Y}\n")
        self.stdout.write("Se borra:")
        for nombre, qs in borrar:
            self.stdout.write(f"  {nombre:40} {qs.count():>7}")
        self.stdout.write(f"\nStock y costo promedio a cero: {Producto.objects.count()} productos")
        self.stdout.write(f"Ventas que se vuelven a contabilizar (desde {desde:%d/%m}): {tickets.count()}")
        if abierta:
            self.stdout.write(f"La toma #{abierta.pk} en conteo se conserva y pasa a ser la toma inicial "
                              f"({abierta.lecturas.filter(anulada=False).count()} lecturas).")

        if not confirmar:
            self.stdout.write(self.style.WARNING("\nNo se borró nada. Para hacerlo, agrega --confirmar."))
            return

        with transaction.atomic():
            for nombre, qs in borrar:
                n, _ = qs.delete()
                self.stdout.write(f"Borrado {nombre}: {n}")
            Producto.objects.update(stock=0, costo_promedio=0)
            if abierta and not abierta.es_inicial:
                abierta.es_inicial = True
                abierta.save(update_fields=["es_inicial"])

            Periodo = m("contabilidad", "PeriodoContable")
            Periodo.objects.create(
                anio=desde.year, mes=desde.month, fecha_inicio=desde.replace(day=1),
                fecha_fin=desde.replace(day=calendar.monthrange(desde.year, desde.month)[1]),
            )
            self.stdout.write(f"Periodo contable {desde:%m/%Y} creado.")

        self.stdout.write("Recalculando el Kardex de todos los productos…")
        n = 0
        for p in Producto.objects.all().iterator():
            recalcular_kardex_producto(p)
            n += 1
            if n % 500 == 0:
                self.stdout.write(f"  {n}…")
        negativos = Producto.objects.filter(stock__lt=0).count()
        self.stdout.write(f"Kardex listo ({n} productos). Con stock negativo por ventas desde "
                          f"{desde:%d/%m} y sin toma aún: {negativos}.")

        from contabilidad.services import procesar_venta_contablemente

        ok, errores = 0, []
        for t in tickets:
            try:
                with transaction.atomic():
                    procesar_venta_contablemente(t)
                ok += 1
            except Exception as e:  # una venta con problema no detiene las demás
                errores.append(f"Ticket {t.numero}: {e}")
        self.stdout.write(f"Ventas contabilizadas de nuevo: {ok}")
        for e in errores[:30]:
            self.stdout.write(self.style.ERROR("  " + e))

        self.stdout.write(self.style.SUCCESS(
            "\nListo. Siguiente paso: carga los costos de las monturas (Inventario › Costos de monturas) "
            "y haz la toma de inventario inicial."))
