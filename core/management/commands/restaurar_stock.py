"""
Devuelve el stock que había antes del reinicio del 02/12/2026.

Toma el stock de cada producto del respaldo del 02/12/2026 (08:52), con los
negativos en cero (core/data/stock_respaldo_02dic2026.csv), y lo registra como
un ajuste de inventario con fecha 01/12/2026 00:00. Así el stock vuelve a la web
y queda dentro del Kardex: las ventas desde el 1/12 lo descuentan normalmente.

    python manage.py restaurar_stock               # solo muestra lo que haría
    python manage.py restaurar_stock --confirmar   # lo hace
    python manage.py restaurar_stock --costos      # después de cargar costos: los pasa al ajuste

No crea asientos contables ni toca las ventas.
"""
import csv
from datetime import datetime, time
from decimal import Decimal
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.kardex import _con_zona, inicio_inventario, recalcular_kardex_producto
from core.models import AjusteInventario, DetalleAjusteInventario, Producto, TomaInventario

ARCHIVO = Path(__file__).resolve().parents[2] / "data" / "stock_respaldo_02dic2026.csv"
MARCA = "Stock restaurado del respaldo del 02/12/2026 (negativos en cero)"


class Command(BaseCommand):
    help = "Devuelve el stock anterior al reinicio (respaldo del 02/12/2026, negativos en cero)."

    def add_arguments(self, parser):
        parser.add_argument("--confirmar", action="store_true")
        parser.add_argument("--costos", action="store_true",
                            help="Pasa el costo de compra actual de cada producto al ajuste ya creado.")

    def handle(self, *args, confirmar=False, costos=False, **opts):
        existente = AjusteInventario.objects.filter(observacion=MARCA).first()
        if costos:
            return self.actualizar_costos(existente)
        if existente:
            raise CommandError(f"El stock ya se restauró (ajuste #{existente.pk}). No se hace dos veces.")

        filas = []
        with open(ARCHIVO, encoding="utf-8") as f:
            for cod, stock, costo in csv.reader(f, delimiter=";"):
                filas.append((cod.strip(), int(stock), Decimal(costo)))
        productos = {p.cod: p for p in Producto.objects.filter(cod__in=[c for c, _, _ in filas])}
        faltan = [c for c, _, _ in filas if c not in productos]
        fecha = _con_zona(datetime.combine(inicio_inventario(), time(0, 0)))
        unidades = sum(s for c, s, _ in filas if c in productos)

        self.stdout.write(f"Productos con stock en el respaldo: {len(filas)} ({unidades} unidades)")
        self.stdout.write(f"Se registran con fecha {fecha:%d/%m/%Y %H:%M}. Los negativos quedan en cero.")
        if faltan:
            self.stdout.write(self.style.WARNING(f"Códigos que ya no existen (se omiten): {len(faltan)}"))
        toma = TomaInventario.objects.filter(estado=TomaInventario.Estado.EN_CONTEO, es_inicial=True).first()
        if toma:
            self.stdout.write(f"La toma #{toma.pk} deja de ser inicial: al cerrarla se comparará con este stock.")
        if not confirmar:
            self.stdout.write(self.style.WARNING("\nNo se cambió nada. Para hacerlo, agrega --confirmar."))
            return

        with transaction.atomic():
            ajuste = AjusteInventario.objects.create(fecha=fecha, observacion=MARCA)
            DetalleAjusteInventario.objects.bulk_create([
                DetalleAjusteInventario(
                    ajuste=ajuste, producto=productos[c], cantidad=s,
                    costo_unitario=costo if costo > 0 else (productos[c].precio_compra or 0),
                    motivo=DetalleAjusteInventario.Motivo.ERROR_REGISTRO,
                )
                for c, s, costo in filas if c in productos and s > 0
            ])
            if toma:
                toma.es_inicial = False
                toma.save(update_fields=["es_inicial"])
            for p in productos.values():
                recalcular_kardex_producto(p)
        con_stock = Producto.objects.filter(stock__gt=0).count()
        self.stdout.write(self.style.SUCCESS(
            f"Listo: ajuste #{ajuste.pk}. Productos con stock ahora: {con_stock}."))

    def actualizar_costos(self, ajuste):
        if not ajuste:
            raise CommandError("Primero restaura el stock con --confirmar.")
        cambiados = []
        with transaction.atomic():
            for d in ajuste.detalles.select_related("producto"):
                nuevo = d.producto.precio_compra or Decimal("0")
                if nuevo > 0 and d.costo_unitario != nuevo:
                    d.costo_unitario = nuevo
                    d.save(update_fields=["costo_unitario"])
                    cambiados.append(d.producto)
            for p in cambiados:
                recalcular_kardex_producto(p)
        self.stdout.write(self.style.SUCCESS(f"Costos pasados al ajuste: {len(cambiados)} productos."))
