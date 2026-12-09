from django import forms
from django.contrib.staticfiles import finders
from django.urls import reverse


from .models import OrdenTrabajo
from .utils_pdf import render_to_pdf
from django.contrib.auth.decorators import login_required, user_passes_test

from accounts.decorators import role_required


import requests  # <--- añade esto
from django.views.decorators.http import require_GET

from reportlab.platypus import Paragraph, Frame
from reportlab.lib.styles import ParagraphStyle

from django.shortcuts import render, redirect
from .models import Venta, Producto, Gasto, MedidaVista, Cliente, TipoLunas, ReciboCorrelativo, TicketVenta, DetalleTicketVenta, Compra, DetalleCompra, Proveedor, KardexMovimiento, PagoTicket, MovimientoCaja, OrdenTrabajo, ReactivacionWhatsApp

from .forms import ClienteForm, MedidaVistaForm, TipoLunasForm, ProductoForm, CompraForm, ProveedorForm, DetalleCompraForm, DetalleTicketVentaForm, DescripcionVentaForm
from django.shortcuts import get_object_or_404

from django.http import JsonResponse
from django.db.models import Count, F, Q, Sum, DecimalField, ExpressionWrapper
from django.db.models import Case, IntegerField, Value, When

from django.views.decorators.csrf import csrf_exempt
import json
from datetime import datetime
from datetime import date

from django.http import HttpResponse
from django.template.loader import render_to_string
import io
from xhtml2pdf import pisa

from django.utils import timezone


from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import mm
from io import BytesIO

import os


from reportlab.lib.units import mm
from django.conf import settings

from django.db import transaction
from django.core.exceptions import ValidationError


from decimal import Decimal

from django.db.models import Max, Sum, OuterRef, Subquery

from django.views.decorators.http import require_http_methods

from django.contrib import messages

from core.kardex import recalcular_kardex_producto


from accounts.forms import LoginForm
from django.contrib.auth import login

from whatsapp.utils import enviar_agradecimiento_ticket
from whatsapp.utils import (
    enviar_aviso_lentes_listos,
    enviar_whatsapp_texto,
    enviar_whatsapp_template,
)


from datetime import timedelta

from dateutil.relativedelta import relativedelta

from whatsapp.utils import (
    enviar_encuesta_7_dias,
    enviar_control_menor_6_meses,
    enviar_renovacion_anual,
    enviar_reactivacion,
)

from django.db.models.functions import Coalesce



import logging
logger = logging.getLogger(__name__)


# ============================================================
# Lista de WhatsApp del día (Puntos IC): solo la envía el asignado
# ============================================================

def _lista_wa_solo_lectura(user):
    """True si hoy la lista de Seguimiento WhatsApp la envía otra persona."""
    try:
        from incentivos.services import puede_enviar_lista_wa
        return not puede_enviar_lista_wa(user)
    except Exception:  # si el módulo de incentivos falla, no bloquea nada
        logger.exception("No se pudo revisar la asignación de la lista de WhatsApp")
        return False


def lista_wa_asignada(view_func):
    from functools import wraps

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if request.method == "POST" and _lista_wa_solo_lectura(request.user):
            messages.error(request, "Hoy la lista de WhatsApp la envía la persona asignada en Puntos IC.")
            return redirect("seguimiento_whatsapp")
        return view_func(request, *args, **kwargs)
    return _wrapped


from contabilidad.services import procesar_venta_contablemente
from contabilidad.services import contabilizar_cobros_ticket


def index(request):
    # Si ya inició sesión, manda al dashboard (o a donde quieras)
    if request.user.is_authenticated:
        return redirect("dashboard")  # o "index" si no tienes dashboard separado

    form = LoginForm(request, data=request.POST or None)

    if request.method == "POST":
        if form.is_valid():
            user = form.get_user()
            login(request, user)
            return redirect("dashboard")  # o a donde quieras entrar

    return render(request, "core/index.html", {"form": form})

@role_required("ADMIN", "SUPERVISOR", "VENDEDOR", "CAJA")
def registrar_venta(request):
    """
    Vista integral:
    - POST + name="buscar_cliente": busca por DNI y prellena formularios.
    - POST + name="guardar_cliente": crea o ACTUALIZA Cliente por DNI; guarda Medida/Lunas si se llenaron.
    - GET: muestra formularios vacíos.
    """
    cliente = None
    medida = None
    ultima_luna = None

    # ---------- BUSCAR POR DNI ----------
    if request.method == 'POST' and 'buscar_cliente' in request.POST:
        dni = (request.POST.get('DNI') or '').strip()
        cliente = Cliente.objects.filter(DNI=dni).last()

        if cliente:
            cliente_form = ClienteForm(instance=cliente)
            medida = MedidaVista.objects.filter(cliente=cliente).order_by(F('fecha_registro').desc(nulls_last=True), '-id').first()
            medida_form = MedidaVistaForm(instance=medida) if medida else MedidaVistaForm()
            ultima_luna = TipoLunas.objects.filter(cliente=cliente).last()
            tipo_lunas_form = TipoLunasForm(instance=ultima_luna) if ultima_luna else TipoLunasForm()
        else:
            # Si no existe, prellenamos el DNI para que el usuario complete y guarde
            cliente_form = ClienteForm(initial={'DNI': dni})
            medida_form = MedidaVistaForm()
            tipo_lunas_form = TipoLunasForm()

    # ---------- GUARDAR (CREAR / ACTUALIZAR POR DNI) ----------
    elif request.method == 'POST' and 'guardar_cliente' in request.POST:
        dni_post = (request.POST.get('DNI') or '').strip()

        # Si el DNI existe, actualiza ese registro; si no, crea uno nuevo
        instancia_cliente = Cliente.objects.filter(DNI=dni_post).last() if dni_post else None

        cliente_form = ClienteForm(request.POST, instance=instancia_cliente)
        medida_form = MedidaVistaForm(request.POST)
        tipo_lunas_form = TipoLunasForm(request.POST)

        if cliente_form.is_valid():
            cliente = cliente_form.save()  # crea o actualiza

            # --- Guardar Medida si hay al menos un dato y el form es válido ---
            if medida_form.is_valid():
                # ¿El usuario llenó algo? (excluimos 'cliente' si no está en el form)
                campos_utiles = [f for f in medida_form.fields if f != 'cliente']
                hay_datos = any(
                    medida_form.cleaned_data.get(f) not in (None, '', 0) 
                    for f in campos_utiles
                )
                if hay_datos:
                    medida = medida_form.save(commit=False)
                    medida.cliente = cliente
                    medida.save()


            # Guarda Tipo de Lunas SOLO si el usuario llenó algo y pasa validación
            if tipo_lunas_form.has_changed() and tipo_lunas_form.is_valid():
                luna = tipo_lunas_form.save(commit=False)
                luna.cliente = cliente
                luna.save()

            # Limpia los formularios para nueva entrada
            return redirect('registrar_cliente')

        # Si Cliente tiene errores, re-render con errores (no bloqueamos por Medida/Lunas)

    # ---------- GET INICIAL ----------
    else:
        cliente_form = ClienteForm()
        medida_form = MedidaVistaForm()
        tipo_lunas_form = TipoLunasForm()

    # ---------- Listados inferiores (para tu tabla/lista) borrar cuando todo esté listo----------
    clientes = Cliente.objects.all()
    medidas = MedidaVista.objects.select_related('cliente').all()

    return render(request, 'core/registro_ventas.html', {
        'cliente_form': cliente_form,
        'medida_form': medida_form,
        'tipo_lunas_form': tipo_lunas_form,
        'cliente': cliente,
        'medida': medida,
        'ultima_luna': ultima_luna,
        'clientes': clientes,
        'medidas': medidas,
        'producto_form': ProductoForm(),
    })

@transaction.atomic
@role_required("ADMIN", "SUPERVISOR", "VENDEDOR", "CAJA")
def registrar_cliente(request):
    cliente = None

    if request.method == 'POST':
        # viene del formulario
        dni = request.POST.get('DNI', '').strip()
        cliente_id = request.POST.get('cliente_id')  # hidden

        # 1. Identificar si el cliente ya existe
        if cliente_id:
            cliente = get_object_or_404(Cliente, id=cliente_id)
            cliente_form = ClienteForm(request.POST, instance=cliente)
        else:
            # si no hay cliente_id, buscamos por DNI
            if dni:
                try:
                    cliente = Cliente.objects.filter(DNI=dni).order_by('id').last()
                    if cliente is None:
                        raise Cliente.DoesNotExist
                    # si lo encontramos, usamos ese objeto
                    cliente_form = ClienteForm(request.POST, instance=cliente)
                except Cliente.DoesNotExist:
                    cliente = None
                    cliente_form = ClienteForm(request.POST)
            else:
                cliente_form = ClienteForm(request.POST)

        medida_form = MedidaVistaForm(request.POST)

        if cliente_form.is_valid() and medida_form.is_valid():
            # 2. Guardar/actualizar cliente (sin duplicar)
            cliente = cliente_form.save()

            # 3. Crear nueva medida vinculada al cliente
            medida = medida_form.save(commit=False)
            medida.cliente = cliente

            # OJO: si fecha_registro es auto_now_add en MedidaVista, NO la asignes.
            # Solo deja esto si tu modelo MedidaVista tiene fecha_registro editable.
            try:
                medida.fecha_registro = cliente.fecha_registro
            except Exception:
                pass

            # OJO: ajusta el nombre exacto del campo (Optometra vs optometra)
            try:
                medida.Optometra = cliente.Optometra
            except Exception:
                pass

            medida.save()

            if cliente_id or (dni and Cliente.objects.filter(DNI=dni).exists()):
                messages.success(request, 'Medida registrada correctamente para el cliente.')
            else:
                messages.success(request, 'Cliente y medida registrados correctamente.')

            # ✅ SI PRESIONÓ "Guardar cliente y receta" -> abrir PDF receta
            if "guardar_cliente_receta" in request.POST:
                return redirect(reverse("receta_pdf", args=[medida.id]))

            # Si no, tu flujo normal
            return redirect('lista_clientes')
    else:
        cliente_form = ClienteForm()
        medida_form = MedidaVistaForm()

    return render(request, 'core/registro_cliente.html', {
        'cliente_form': cliente_form,
        'medida_form': medida_form,
    })

@role_required("ADMIN", "SUPERVISOR")
def crear_producto(request):
    if request.method == 'POST':
        producto_id = request.POST.get('producto_id')
        if producto_id:
            producto = get_object_or_404(Producto, pk=producto_id)
            form = ProductoForm(request.POST, instance=producto)
        else:
            form = ProductoForm(request.POST)

        if form.is_valid():
            form.save()
            return redirect('crear_producto')
    else:
        form = ProductoForm()
    
    compras = Producto.objects.all()
    return render(request, 'core/compras.html', {'producto_form': form, 'compras': compras})

@role_required("ADMIN", "SUPERVISOR")
def lista_compras(request):
    compras = Producto.objects.all()
    producto_form = ProductoForm()  # instancia vacía del formulario
    return render(request, 'core/compras.html', {
        'compras': compras,
        'producto_form': producto_form
    })


@role_required("ADMIN", "SUPERVISOR")
def editar_producto(request, pk):
    producto = get_object_or_404(Producto, pk=pk)
    if request.method == 'POST':
        form = ProductoForm(request.POST, instance=producto)
        if form.is_valid():
            form.save()
            return redirect('lista_compras')  # Redirige a donde muestra la lista
    else:
        form = ProductoForm(instance=producto)
    return render(request, 'core/compras.html', {'form': form})

@role_required("ADMIN", "SUPERVISOR")
def eliminar_producto(request, pk):
    """
    Elimina un producto solo si nunca se compró ni se vendió.
    Si tiene historial, lo desactiva: borrarlo dejaría compras,
    ventas y costos sin su producto.
    """

    from contabilidad.models import DetallePropuestaCostoVenta

    producto = get_object_or_404(Producto, pk=pk)

    if request.method == 'POST':

        tiene_historial = (
            DetalleCompra.objects.filter(producto=producto).exists()
            or DetalleTicketVenta.objects.filter(producto=producto).exists()
            or DetallePropuestaCostoVenta.objects.filter(producto=producto).exists()
        )

        if tiene_historial:
            if producto.activo:
                producto.activo = False
                producto.save(update_fields=["activo"])
            messages.warning(
                request,
                f"El producto {producto.cod} tiene compras o ventas registradas, "
                "así que no se eliminó: se marcó como inactivo.",
            )
        else:
            codigo = producto.cod
            producto.delete()
            messages.success(request, f"Producto {codigo} eliminado.")

        return redirect('lista_compras')

    return render(request, 'core/confirmar_eliminar.html', {'producto': producto})



def productos_por_codigo(q, limite=20):
    """
    Productos cuyo código contiene q, ordenados por relevancia:
    primero el código exacto (lo que envía la lectora de códigos de barra),
    luego los que empiezan con q y al final los que solo lo contienen.
    """
    q = (q or "").strip()
    if not q:
        return Producto.objects.none()
    return (
        Producto.objects.filter(cod__icontains=q)
        .annotate(
            prioridad_busqueda=Case(
                When(cod__iexact=q, then=Value(0)),
                When(cod__istartswith=q, then=Value(1)),
                default=Value(2),
                output_field=IntegerField(),
            )
        )
        .order_by("prioridad_busqueda", "cod")[:limite]
    )


def producto_por_codigo_exacto(cod):
    """Busca un producto por su código exacto (ignorando espacios y mayúsculas)."""
    cod = (cod or "").strip()
    if not cod:
        return None
    producto = Producto.objects.filter(cod=cod).first()
    if producto is None:
        producto = Producto.objects.filter(cod__iexact=cod).first()
    return producto


@role_required("ADMIN", "SUPERVISOR", "CAJA", "VENDEDOR")
def buscar_codigos(request):
    productos = productos_por_codigo(request.GET.get("q", ""), limite=20)
    data = list(productos.values("cod", "descripcion"))
    return JsonResponse(data, safe=False)


@role_required("ADMIN", "SUPERVISOR", "CAJA", "VENDEDOR")
def detalle_producto_por_codigo(request):
    cod = request.GET.get("cod") or request.GET.get("codigo") or ""
    producto = producto_por_codigo_exacto(cod)
    if producto is None:
        return JsonResponse({})
    data = {
        "cod": producto.cod,
        "descripcion": producto.descripcion,
        "precio_venta": producto.precio_venta,
        "precio_compra": producto.precio_compra,
        "stock": producto.stock,
        "tipo": producto.tipo,
    }
    return JsonResponse(data)




from io import BytesIO
from django.http import HttpResponse
from django.conf import settings
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import mm
from reportlab.lib.utils import ImageReader
import os, json
from datetime import datetime
import textwrap

# Este es el que imprime el ticket
@role_required("ADMIN", "SUPERVISOR", "CAJA", "VENDEDOR")
def generar_ticket_pdf(request):
    buffer = BytesIO()

    # ========= AJUSTE REAL PARA TIQUETERA =========
    WIDTH_MM = 80
    HEIGHT_MM = 270
    MARGIN_MM = 3

    PAGE_W = WIDTH_MM * mm
    PAGE_H = HEIGHT_MM * mm

    LEFT_X   = MARGIN_MM * mm
    RIGHT_X  = (WIDTH_MM - MARGIN_MM) * mm
    CENTER_X = (WIDTH_MM / 2) * mm

    COL_QTY_X      = LEFT_X
    COL_DESC_X     = (MARGIN_MM + 12) * mm
    COL_SUBTOTAL_X = (WIDTH_MM - MARGIN_MM) * mm

    p = canvas.Canvas(buffer, pagesize=(PAGE_W, PAGE_H))

    # =========================================================
    # ✅ 0) SI VIENE numero: LEER TODO DESDE BD (RECOMENDADO)
    # =========================================================
    numero = request.GET.get("numero")
    ticket = None

    if numero:
        try:
            numero_int = int(numero)
            ticket = TicketVenta.objects.select_related("cliente").get(numero=numero_int)  # ✅ columna numero
        except (ValueError, TicketVenta.DoesNotExist):
            return HttpResponseBadRequest("No se encontró el ticket en la BD para ese número.")

    # ---------- Valores por defecto (modo antiguo por GET) ----------
    cliente = request.GET.get('cliente', 'Cliente no definido')
    telefono = request.GET.get('telefono', '')
    vendedor = request.GET.get('vendedor', '')
    fecha_sistema = request.GET.get('fecha_sistema', datetime.now().strftime('%d/%m/%Y'))
    hora_sistema = request.GET.get('hora_sistema', datetime.now().strftime('%H:%M'))
    fecha_entrega = request.GET.get('fecha_entrega', datetime.now().strftime('%d/%m/%Y'))
    hora_entrega = request.GET.get('hora_entrega', '--:--')

    a_cuenta = request.GET.get('a_cuenta', '0.00')
    saldo = request.GET.get('saldo', '0.00')
    puntos_ic = request.GET.get('puntos_ic', '0.00')

    detalles = []
    receta_data = {}
    nombres_productos = []

    # ---------- Si hay ticket: sobreescribir con datos reales ----------
    if ticket:
        # cliente / vendedor
        cliente = ticket.cliente.nombre if ticket.cliente else "Sin cliente"
        telefono = getattr(ticket.cliente, "telefono", "") if ticket.cliente else ""
        vendedor = ticket.vendedor or ""

        # emisión / entrega
        fecha_sistema = ticket.fecha_emision.strftime("%d/%m/%Y") if ticket.fecha_emision else datetime.now().strftime("%d/%m/%Y")
        hora_sistema  = ticket.hora_emision.strftime("%H:%M") if getattr(ticket, "hora_emision", None) else datetime.now().strftime("%H:%M")
        fecha_entrega = ticket.fecha_entrega or ""
        hora_entrega  = ticket.hora_entrega or "--:--"

        # montos/puntos
        a_cuenta = f"{ticket.a_cuenta:.2f}"
        saldo    = f"{ticket.saldo:.2f}"
        puntos_ic = str(ticket.puntos_ic or 0)

        # detalles desde BD (para que nunca dependas del GET)
        detalles = []
        det_qs = DetalleTicketVenta.objects.filter(ticket_numero=ticket).order_by("id")
        for d in det_qs:
            detalles.append({
                "cantidad": d.cantidad,
                "descripcion": d.descripcion or "",
                "precio": float(d.precio or 0),
            })

        numero_formateado = f"{ticket.numero:06d}"
    else:
        # si NO viene numero, recién usa el modo antiguo con GET (opcional)
        cliente = request.GET.get('cliente', 'Cliente no definido')
        telefono = request.GET.get('telefono', '')
        vendedor = request.GET.get('vendedor', '')
        fecha_sistema = request.GET.get('fecha_sistema', datetime.now().strftime('%d/%m/%Y'))
        hora_sistema = request.GET.get('hora_sistema', datetime.now().strftime('%H:%M'))
        fecha_entrega = request.GET.get('fecha_entrega', datetime.now().strftime('%d/%m/%Y'))
        hora_entrega = request.GET.get('hora_entrega', '--:--')
        a_cuenta = request.GET.get('a_cuenta', '0.00')
        saldo = request.GET.get('saldo', '0.00')
        puntos_ic = request.GET.get('puntos_ic', '0.00')

        detalles_json = request.GET.get('detalles', '[]')
        try:
            detalles = json.loads(detalles_json)
        except Exception:
            detalles = []

        # si no mandan numero, no inventes ultimo_id: mejor un fijo
        numero_formateado = "------"

    # Datos empresa
    RUC_EMPRESA = "RUC: 10429550101"
    DIR_EMPRESA = "Dirección: Jr. Camaná N° 560, Cercado de Lima"
    TELS_EMPRESA = "Cel: 952305913 / 914300701"

    try:
        puntos_int = int(float(puntos_ic))
    except Exception:
        puntos_int = 0

    def wrap_text(text, max_chars=32):
        return textwrap.wrap(str(text or ""), max_chars) or [""]

    def hr(y_mm):
        y = y_mm * mm
        p.line(LEFT_X, y, RIGHT_X, y)

    # ====== Número de Ticket (formato) ======
    if ticket:
        numero_formateado = f"{int(ticket.numero):06d}"   # ✅ siempre el correlativo real
    else:
        # modo antiguo (GET). No uses id.
        try:
            numero_formateado = f"{int(numero):06d}" if numero else "------"
        except Exception:
            numero_formateado = "------"

    # =========================================================
    # ✅ FUNCIÓN QUE DIBUJA 1 RECIBO EN LA HOJA ACTUAL
    # =========================================================
    def dibujar_recibo(copia_n: int):
        total_calc = 0.0
        y = 257  # en mm

        # ====== LOGO ======
        ruta_logo = finders.find("core/img/logo.png")
        if ruta_logo and os.path.exists(ruta_logo):
            logo = ImageReader(ruta_logo)
            ancho_logo_pt = 90
            alto_logo_pt = 35
            x_centro_logo = (PAGE_W - ancho_logo_pt) / 2
            p.drawImage(logo, x_centro_logo, y * mm, width=ancho_logo_pt, height=alto_logo_pt,
                        preserveAspectRatio=True, mask='auto')
            y -= 6
        else:
            p.setFont("Helvetica-Bold", 11)
            p.drawCentredString(CENTER_X, y * mm, "OPTICA IC")
            y -= 8

        # ====== RUC / Dirección / Celulares ======
        p.setFont("Helvetica", 9.5)
        p.drawCentredString(CENTER_X, y * mm, RUC_EMPRESA); y -= 4
        for ln in wrap_text(DIR_EMPRESA, 32):
            p.drawCentredString(CENTER_X, y * mm, ln); y -= 4
        for ln in wrap_text(TELS_EMPRESA, 32):
            p.drawCentredString(CENTER_X, y * mm, ln); y -= 4
        y -= 4

        # ====== Número ======
        p.setFont("Helvetica-Bold", 11)
        p.drawCentredString(CENTER_X, y * mm, f"Recibo N\u00B0 {numero_formateado}")
        y -= 12

        # ====== Datos del cliente ======
        p.setFont("Helvetica", 9.5)
        p.drawString(LEFT_X, y * mm, f"Cliente: {cliente}"); y -= 5
        p.drawString(LEFT_X, y * mm, f"Teléfono: {telefono}"); y -= 5
        p.drawString(LEFT_X, y * mm, f"Vendedor: {vendedor}"); y -= 5
        p.drawString(LEFT_X, y * mm, f"Emisión: {fecha_sistema} {hora_sistema}"); y -= 5
        p.drawString(LEFT_X, y * mm, f"Entrega: {fecha_entrega} {hora_entrega}"); y -= 6

        hr(y); y -= 6

        # Encabezado productos
        p.setFont("Helvetica-Bold", 9.5)
        p.drawString(COL_QTY_X, y * mm, "Cant.")
        p.drawString(COL_DESC_X, y * mm, "Producto")
        p.drawRightString(COL_SUBTOTAL_X, y * mm, "Subtotal")
        y -= 5
        p.setFont("Helvetica", 9.5)

        # Productos
        for item in detalles:
            cantidad = str(item.get("cantidad", "1"))
            descripcion = item.get("descripcion", "")
            precio = float(item.get("precio", 0) or 0)

            subtotal = precio
            total_calc += subtotal

            lineas_desc = textwrap.wrap(descripcion, 24) or [""]

            p.drawString(COL_QTY_X, y * mm, cantidad)
            p.drawRightString(COL_SUBTOTAL_X, y * mm, f"{subtotal:.2f}")
            p.drawString(COL_DESC_X, y * mm, lineas_desc[0])
            y -= 5

            for desc_line in lineas_desc[1:]:
                p.drawString(COL_DESC_X, y * mm, desc_line)
                y -= 5

            if y < 25:
                hr(y); y -= 6
                p.setFont("Helvetica-Oblique", 9)
                return

        # Totales (si existe ticket, usa sus montos; si no, usa cálculo)
        hr(y); y -= 6
        p.setFont("Helvetica-Bold", 10)
        if ticket:
            p.drawRightString(COL_SUBTOTAL_X, y * mm, f"Total: S/ {ticket.total:.2f}"); y -= 5
            p.drawRightString(COL_SUBTOTAL_X, y * mm, f"A cuenta: S/ {ticket.a_cuenta:.2f}"); y -= 5
            p.drawRightString(COL_SUBTOTAL_X, y * mm, f"Saldo: S/ {ticket.saldo:.2f}"); y -= 8
        else:
            p.drawRightString(COL_SUBTOTAL_X, y * mm, f"Total: S/ {total_calc:.2f}"); y -= 5
            p.drawRightString(COL_SUBTOTAL_X, y * mm, f"A cuenta: S/ {a_cuenta}"); y -= 5
            p.drawRightString(COL_SUBTOTAL_X, y * mm, f"Saldo: S/ {saldo}"); y -= 8

        # Despedida + puntos
        p.setFont("Helvetica-Bold", 10)
        p.drawCentredString(CENTER_X, y * mm, "¡Gracias por su preferencia!")
        y -= 6

        msg = f"Ud ha ganado {puntos_int} puntos IC que podrá canjear en su próxima compra"
        p.setFont("Helvetica", 9.5)
        for ln in wrap_text(msg, 34):
            p.drawCentredString(CENTER_X, y * mm, ln)
            y -= 5

        y -= 2
        hr(y); y -= 6
        p.setFont("Helvetica-Oblique", 9)

    # =========================================================
    # ✅ 1) IMPRIMIR RECIBO 3 VECES (3 hojas)
    # =========================================================
    for copia in (1, 2, 3):
        dibujar_recibo(copia)
        p.showPage()

    # =========================================================
    # ✅ 2) IMPRIMIR OT 1 VEZ (1 hoja)
    # =========================================================
    dibujar_orden_trabajo(
        p,
        ancho_mm=WIDTH_MM,
        alto_mm=HEIGHT_MM,
        numero=numero_formateado,
        productos=nombres_productos,
        fecha_emision=fecha_sistema,
        hora_emision=hora_sistema,
        fecha_entrega=fecha_entrega,
        hora_entrega=hora_entrega,
        telefono=telefono,
        cliente=cliente,
        vendedor=vendedor,
        receta=receta_data,
    )
    p.showPage()

    p.save()
    pdf_value = buffer.getvalue()
    buffer.close()

    response = HttpResponse(pdf_value, content_type="application/pdf")
    response["Content-Disposition"] = 'inline; filename="ticket.pdf"'
    return response

from io import BytesIO
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from reportlab.pdfgen import canvas
from reportlab.lib.units import mm
from datetime import datetime

from .models import MedidaVista  # ajusta si tu modelo se llama distinto

@role_required("ADMIN", "SUPERVISOR", "CAJA", "VENDEDOR")
def receta_pdf(request, medida_id):
    medida = get_object_or_404(MedidaVista, id=medida_id)
    cliente = medida.cliente  # ajusta si tu FK se llama diferente

    buffer = BytesIO()

    WIDTH_MM = 80
    HEIGHT_MM = 270
    PAGE_W = WIDTH_MM * mm
    PAGE_H = HEIGHT_MM * mm

    p = canvas.Canvas(buffer, pagesize=(PAGE_W, PAGE_H))

    receta_data = {
        "esf_lejos_OD": medida.esf_lejos_OD,
        "cil_lejos_OD": medida.cil_lejos_OD,
        "eje_lejos_OD": medida.eje_lejos_OD,
        "DIP_lejos_OD": medida.DIP_lejos_OD,
        "Add_lejos_OD": getattr(medida, "Add_lejos_OD", ""),
        "AV_lejos_OD": getattr(medida, "AV_lejos_OD", ""),

        "esf_lejos_OI": medida.esf_lejos_OI,
        "cil_lejos_OI": medida.cil_lejos_OI,
        "eje_lejos_OI": medida.eje_lejos_OI,
        "DIP_lejos_OI": medida.DIP_lejos_OI,
        "Add_lejos_OI": getattr(medida, "Add_lejos_OI", ""),
        "AV_lejos_OI": getattr(medida, "AV_lejos_OI", ""),

        "esf_cerca_OD": getattr(medida, "esf_cerca_OD", ""),
        "cil_cerca_OD": getattr(medida, "cil_cerca_OD", ""),
        "eje_cerca_OD": getattr(medida, "eje_cerca_OD", ""),
        "DIP_cerca_OD": getattr(medida, "DIP_cerca_OD", ""),
        "AV_cerca_OD": getattr(medida, "AV_cerca_OD", ""),

        "esf_cerca_OI": getattr(medida, "esf_cerca_OI", ""),
        "cil_cerca_OI": getattr(medida, "cil_cerca_OI", ""),
        "eje_cerca_OI": getattr(medida, "eje_cerca_OI", ""),
        "DIP_cerca_OI": getattr(medida, "DIP_cerca_OI", ""),
        "AV_cerca_OI": getattr(medida, "AV_cerca_OI", ""),
    }

    # Datos básicos
    fecha_emision = (
    medida.fecha_registro.strftime("%d/%m/%Y")
    if medida.fecha_registro
    else ""
)
    vendedor = request.user.get_full_name() or request.user.username

    # >>> REUSA tu helper tal cual lo tienes <<<
    dibujar_receta(
        p,
        ancho_mm=WIDTH_MM,
        alto_mm=HEIGHT_MM,
        cliente=getattr(cliente, "nombre", str(cliente)),
        telefono=getattr(cliente, "telefono", ""),
        fecha_emision=fecha_emision,
        vendedor=vendedor,
        receta=receta_data,
    )

    p.save()
    pdf_value = buffer.getvalue()
    buffer.close()

    response = HttpResponse(pdf_value, content_type="application/pdf")
    response["Content-Disposition"] = 'inline; filename="receta.pdf"'
    return response



# views.py (añadir al final o donde prefieras)
from django.views.decorators.http import require_POST
from django.http import HttpResponseBadRequest

import json
from decimal import Decimal

from django.db import transaction

from .models import (
    TicketVenta,
    DetalleTicketVenta,
    ReciboCorrelativo,
    Cliente,
    Producto,
)

def _buscar_venta_duplicada(data, fecha_emision):
    """
    Busca un ticket del mismo cliente, del mismo día, con el mismo total
    y los mismos productos (descripción, cantidad e importe).
    Devuelve el ticket existente o None.
    """

    nombre_cliente = (data.get("cliente") or "").strip()
    if not nombre_cliente:
        return None

    cliente = Cliente.objects.filter(nombre=nombre_cliente).first()
    if not cliente:
        return None

    try:
        total = Decimal(str(data.get("total", "0") or "0")).quantize(Decimal("0.01"))

        nuevos = sorted(
            (
                (det.get("descripcion") or "").strip(),
                int(det.get("cantidad", 0) or 0),
                Decimal(str(det.get("precio", "0") or "0")).quantize(Decimal("0.01")),
            )
            for det in data.get("detalles", [])
        )
    except (ArithmeticError, TypeError, ValueError):
        return None

    candidatos = (
        TicketVenta.objects
        .filter(cliente=cliente, fecha_emision=fecha_emision, total=total)
        .prefetch_related("detalles")
        .order_by("-numero")
    )

    for ticket in candidatos:
        existentes = sorted(
            (
                (d.descripcion or "").strip(),
                d.cantidad,
                Decimal(d.precio).quantize(Decimal("0.01")),
            )
            for d in ticket.detalles.all()
        )

        if existentes == nuevos:
            return ticket

    return None


@login_required
@role_required("ADMIN", "SUPERVISOR", "CAJA", "VENDEDOR")
@require_POST
def guardar_ticket(request):
    try:
        data = json.loads(request.body)
    except json.JSONDecodeError:
        return HttpResponseBadRequest("JSON inválido")

    # ========================================================
    # 0. FECHA DE EMISIÓN
    # ========================================================

    fecha_emision_str = (
        data.get("fecha_emision") or ""
    ).strip()

    if fecha_emision_str:
        try:
            fecha_emision = datetime.strptime(
                fecha_emision_str,
                "%d/%m/%Y"
            ).date()

        except ValueError:
            fecha_emision = timezone.localdate()

    else:
        fecha_emision = timezone.localdate()

    # ========================================================
    # 0.1 HORA DE ENTREGA (formato estándar "5:30 p. m.")
    # ========================================================

    from core.horas import normalizar_hora_entrega

    hora_entrega = normalizar_hora_entrega(data.get("hora_entrega", ""))

    if hora_entrega is None:
        return JsonResponse(
            {
                "ok": False,
                "error": (
                    "Hora de entrega inválida. Escríbela con a. m. o p. m., por ejemplo "
                    "5:30 p. m. o 17:30. La venta NO se registró."
                ),
            },
            status=400,
        )

    # ========================================================
    # PROCESAR VENTA
    # ========================================================

    with transaction.atomic():

        # ====================================================
        # 1. CORRELATIVO
        # ====================================================
        #
        # El bloqueo del correlativo hace que las ventas se
        # registren de una en una, así la verificación de
        # duplicados también funciona con dos pestañas abiertas.

        correlativo, _ = (
            ReciboCorrelativo.objects
            .select_for_update()
            .get_or_create(pk=1)
        )

        # ====================================================
        # 1.1 VENTA DUPLICADA
        # ====================================================

        if not data.get("confirmar_duplicado"):
            duplicado = _buscar_venta_duplicada(data, fecha_emision)

            if duplicado:
                return JsonResponse(
                    {
                        "ok": False,
                        "duplicado": True,
                        "numero_existente": duplicado.numero,
                        "error": (
                            f"La venta ya se generó con el ticket "
                            f"N.º {duplicado.numero:06d}."
                        ),
                    },
                    status=409,
                )

        correlativo.numero_actual += 1
        numero = correlativo.numero_actual

        correlativo.save()

        # ====================================================
        # 2. CLIENTE
        # ====================================================

        nombre_cliente = (
            data.get("cliente") or ""
        )

        cliente = (
            Cliente.objects
            .filter(nombre=nombre_cliente)
            .first()
            if nombre_cliente
            else None
        )

        # ====================================================
        # 3. MONTOS
        # ====================================================

        total = Decimal(
            str(
                data.get("total", "0")
                or "0"
            )
        )

        a_cuenta = Decimal(
            str(
                data.get("a_cuenta", "0")
                or "0"
            )
        )

        medio_pago = (
            data.get("medio_pago") or ""
        ).strip().upper()

        saldo = total - a_cuenta

        if saldo < 0:
            saldo = Decimal("0")

        # ====================================================
        # 4. CREAR TICKET
        # ====================================================

        ticket = TicketVenta.objects.create(
            numero=numero,
            cliente=cliente,
            vendedor=data.get(
                "vendedor",
                ""
            ),

            fecha_emision=fecha_emision,

            fecha_entrega=data.get(
                "fecha_entrega",
                ""
            ),

            hora_entrega=hora_entrega,

            total=total,
            a_cuenta=a_cuenta,
            saldo=saldo,

            puntos_ic=int(
                data.get(
                    "puntos_ic",
                    0
                )
                or 0
            ),
        )

        # ====================================================
        # 5. ORDEN DE TRABAJO
        # ====================================================

        OrdenTrabajo.objects.create(
            ticket=ticket,
            estado="LAB_PEDIDO",
            ts_lab_pedido=timezone.now(),
        )

        # ====================================================
        # 6. WHATSAPP
        # ====================================================

        try:
            enviar_agradecimiento_ticket(
                ticket
            )

        except Exception as e:
            print(
                "ERROR ENVIANDO "
                "AGRADECIMIENTO WHATSAPP:",
                e
            )

        # ====================================================
        # 7. PAGO INICIAL
        # ====================================================

        medios_validos = {
            "EFECTIVO",
            "YAPE",
            "TARJETA",
            "TRANSFERENCIA",
        }

        if (
            a_cuenta > 0
            and medio_pago in medios_validos
        ):

            PagoTicket.objects.create(
                ticket=ticket,
                medio_pago=medio_pago,
                monto=a_cuenta,
            )

        # ====================================================
        # 8. DETALLES
        # ====================================================

        productos_afectados = set()

        print(
            "===== DETALLES RECIBIDOS ====="
        )

        print(
            data.get(
                "detalles",
                []
            )
        )

        print(
            "TOTAL FILAS:",
            len(
                data.get(
                    "detalles",
                    []
                )
            )
        )

        print(
            "=============================="
        )

        for det in data.get(
            "detalles",
            []
        ):

            descripcion = det.get(
                "descripcion",
                ""
            )

            cantidad = int(
                det.get(
                    "cantidad",
                    0
                )
                or 0
            )

            precio = Decimal(
                str(
                    det.get(
                        "precio",
                        "0"
                    )
                    or "0"
                )
            )

            cod = (
                det.get("cod")
                or ""
            )

            producto = None

            # -----------------------------------------------
            # BUSCAR PRODUCTO POR CÓDIGO
            # -----------------------------------------------

            if cod:

                producto = (
                    Producto.objects
                    .select_for_update()
                    .filter(
                        cod=cod
                    )
                    .first()
                )

            # -----------------------------------------------
            # SI NO ENCUENTRA POR CÓDIGO,
            # BUSCAR POR DESCRIPCIÓN
            # -----------------------------------------------

            if (
                not producto
                and descripcion
            ):

                producto = (
                    Producto.objects
                    .select_for_update()
                    .filter(
                        descripcion=descripcion
                    )
                    .first()
                )

            # Montura escrita a mano: si el código de modelo de la
            # descripción ("ML2099-01") es de una sola montura con
            # stock, se vincula para que el stock baje (09/12/2026).
            if not producto and descripcion and "MONTURA" in descripcion.upper():
                from core.inventario import buscar_montura_por_descripcion

                producto = buscar_montura_por_descripcion(descripcion)

            # -----------------------------------------------
            # CREAR DETALLE DEL TICKET
            # -----------------------------------------------

            DetalleTicketVenta.objects.create(
                ticket_numero=ticket,
                producto=producto,
                descripcion=descripcion,
                cantidad=cantidad,
                precio=precio,
            )

            if producto:
                productos_afectados.add(
                    producto.id
                )

        # ====================================================
        # 9. PROGRAMAR PROCESAMIENTO CONTABLE
        # ====================================================
        #
        # Se ejecuta SOLO después de que la transacción de
        # venta termine correctamente.
        #
        # Si Contabilidad tiene algún problema, no anulamos
        # ni perdemos la venta comercial.
        # ====================================================

        ticket_id = ticket.id

        def procesar_contabilidad_despues_de_guardar():

            try:

                ticket_contable = (
                    TicketVenta.objects
                    .get(
                        id=ticket_id
                    )
                )

                resultado = (
                    procesar_venta_contablemente(
                        ticket_contable
                    )
                )

                print(
                    "===================================="
                )

                print(
                    "CONTABILIDAD AUTOMÁTICA "
                    f"TICKET {ticket_contable.numero}"
                )

                print(
                    "Asiento venta:",
                    (
                        resultado[
                            "asiento_venta"
                        ].numero
                        if resultado[
                            "asiento_venta"
                        ]
                        else None
                    )
                )

                print(
                    "Propuesta costo:",
                    (
                        resultado[
                            "propuesta_costo"
                        ].id
                        if resultado[
                            "propuesta_costo"
                        ]
                        else None
                    )
                )

                print(
                    "Asientos cobro nuevos:",
                    len(
                        resultado[
                            "asientos_cobro"
                        ]
                    )
                )

                print(
                    "Pagos omitidos:",
                    resultado[
                        "pagos_omitidos"
                    ]
                )

                print(
                    "===================================="
                )

            except Exception as e:

                print(
                    "===================================="
                )

                print(
                    "ERROR PROCESANDO "
                    "CONTABILIDAD DEL TICKET",
                    ticket_id,
                    ":",
                    e
                )

                print(
                    "La venta quedó guardada. "
                    "La contabilidad puede "
                    "procesarse posteriormente."
                )

                print(
                    "===================================="
                )

        transaction.on_commit(
            procesar_contabilidad_despues_de_guardar
        )

    # ========================================================
    # 10. RESPUESTA
    # ========================================================

    return JsonResponse({
        "ok": True,
        "numero": numero,
        "fecha_emision": (
            fecha_emision.strftime(
                "%Y-%m-%d"
            )
        ),
    })

# Funciones auxiliares para impresión de medidas
# No alteran los valores almacenados en la base de datos.

def dibujar_orden_trabajo(p, ancho_mm=80, alto_mm=270, *, numero=None, productos=None, fecha_emision=None, hora_emision=None, fecha_entrega=None, hora_entrega=None, telefono=None, cliente=None, vendedor=None, receta=None):
    """
    Dibuja la 2da hoja (Orden de trabajo) en el canvas 'p'.
    Usa el mismo tamaño de página térmica (90mm x 270mm).
    """
    # Nueva página
    #p.showPage()
    if receta is None:
        receta = {}

    # Medidas bases
    y = 260    # “línea base” en mm desde arriba
    x_izq = 10 # margen izquierdo
    x_centro = (ancho_mm / 2) * mm

    # Encabezado
    p.setFont("Helvetica-Bold", 12)
    p.drawCentredString(x_centro, y * mm, f"OT #{numero}")
    y -= 10

    # 👇 Cambiar a normal antes de imprimir fechas
    p.setFont("Helvetica", 10)
    
    # Fechas
    p.drawString(10 * mm, y * mm, f"Emisión: {fecha_emision} {hora_emision}")
    y -= 7
    p.drawString(10 * mm, y * mm, f"Entrega: {fecha_entrega} {hora_entrega}")
    y -= 7

    # Vendedor (útil para taller)
    if vendedor:
        p.drawString(x_izq * mm, y * mm, f"Vendedor: {vendedor}")
        y -= 7

    # Línea
    p.drawString(x_izq * mm, y * mm, "-" * 60)
    y -= 6

    # Productos
    p.setFont("Helvetica-Bold", 11)
    p.drawString(x_izq * mm, y * mm, "Productos / Trabajo:")
    y -= 6
    p.setFont("Helvetica", 9)

    if not productos:
        productos = []

    max_chars = 40  # ancho de línea aprox. para el rollo térmico
    idx = 1
    for prod in productos:
        for i, linea in enumerate(textwrap.wrap(prod, max_chars)):
            bullet = f"{idx}. " if i == 0 else "    "
            p.drawString(x_izq * mm, y * mm, bullet + linea)
            y -= 5
        idx += 1

   # Línea
    p.drawString(x_izq * mm, y * mm, "-" * 60)
    y -= 6


    # Tabla (LEJOS)
    p.setFont("Helvetica-Bold", 10)
    p.drawString(x_izq * mm, y * mm, "Visión de Lejos")
    y -= 6
    p.setFont("Helvetica", 9)

    # Cabeceras
    headers = ["", "Esf", "Cil", "Eje","DIP", "Add"]
    col_x = [x_izq, x_izq+10, x_izq+20, x_izq+30, x_izq+40, x_izq+50, x_izq+60]  # mm aprox en rollo 80/90mm
    for i, h in enumerate(headers):
        p.drawString(col_x[i] * mm, y * mm, h)
    y -= 5

    # Fila OD lejos
    def formato_signo(valor):
        try:
            num = float(valor)

            if num > 0:
                return f"+{num:.2f}"
            elif num < 0:
                return f"{num:.2f}"
            else:
                return "0"

        except:
            return str(valor)

    def formato_cilindro_eje(valor):
        if valor is None or str(valor).strip() == "":
            return "0"
        try:
            if float(str(valor).replace(",", ".")) == 0:
                return "0"
        except (ValueError, TypeError):
            pass
        return str(valor)

    fila_OD = [
        "OD",
        formato_signo(receta.get("esf_lejos_OD", "")),
        formato_signo(receta.get("cil_lejos_OD", "")),
        formato_cilindro_eje(receta.get("eje_lejos_OD", "")),
        receta.get("DIP_lejos_OD", ""),
        receta.get("Add_lejos_OD", ""),
        #receta.get("AV_lejos_OD", ""),
    ]
    for i, val in enumerate(fila_OD):
        p.drawString(col_x[i] * mm, y * mm, str(val))
    y -= 5

    # Fila OI lejos
    fila_OI = [
        "OI",
        formato_signo(receta.get("esf_lejos_OI", "")),
        formato_signo(receta.get("cil_lejos_OI", "")),
        formato_cilindro_eje(receta.get("eje_lejos_OI", "")),
        receta.get("DIP_lejos_OI", ""),
        receta.get("Add_lejos_OI", ""),
        #receta.get("AV_lejos_OI", ""),
    ]
    for i, val in enumerate(fila_OI):
        p.drawString(col_x[i] * mm, y * mm, str(val))
    y -= 6

    # Si hay CERCA, dibuja tabla de cerca
    tiene_cerca = any(receta.get(k) for k in [
        "esf_cerca_OD","cil_cerca_OD","eje_cerca_OD","DIP_cerca_OD","AV_cerca_OD",
        "esf_cerca_OI","cil_cerca_OI","eje_cerca_OI","DIP_cerca_OI","AV_cerca_OI",
    ])
    if tiene_cerca:
        p.setFont("Helvetica-Bold", 10)
        p.drawString(x_izq * mm, y * mm, "Visión de Cerca")
        y -= 6
        p.setFont("Helvetica", 9)
        headers_c = ["", "Esf", "Cil", "Eje", "DIP"]
        colc_x = [x_izq, x_izq+10, x_izq+20, x_izq+30, x_izq+40, x_izq+50]
        for i, h in enumerate(headers_c):
            p.drawString(colc_x[i] * mm, y * mm, h)
        y -= 5

        fila_ODc = [
            "OD",
            formato_signo(receta.get("esf_cerca_OD", "")),
            formato_signo(receta.get("cil_cerca_OD", "")),
            formato_cilindro_eje(receta.get("eje_cerca_OD", "")),
            receta.get("DIP_cerca_OD", ""),
            #receta.get("AV_cerca_OD", ""),
        ]
        for i, val in enumerate(fila_ODc):
            p.drawString(colc_x[i] * mm, y * mm, str(val))
        y -= 5

        fila_OIc = [
            "OI",
            formato_signo(receta.get("esf_cerca_OI", "")),
            formato_signo(receta.get("cil_cerca_OI", "")),
            formato_cilindro_eje(receta.get("eje_cerca_OI", "")),
            receta.get("DIP_cerca_OI", ""),
            #receta.get("AV_cerca_OI", ""),
        ]
        for i, val in enumerate(fila_OIc):
            p.drawString(colc_x[i] * mm, y * mm, str(val))
        y -= 6

   # Línea
    p.drawString(x_izq * mm, y * mm, "-" * 80)

    # Espacio para observaciones/taller
    y -= 6
    p.setFont("Helvetica-Bold", 10)
    p.drawString(x_izq * mm, y * mm, "Observaciones:")
    y -= 30
    p.setFont("Helvetica", 10)
    p.drawString(x_izq * mm, (y+22) * mm, "____________________________")
    p.drawString(x_izq * mm, (y+14) * mm, "____________________________")
    p.drawString(x_izq * mm, (y+6)  * mm, "____________________________")
    y -= 10


    # Línea de corte
    p.drawString(x_izq * mm, y * mm, "-" * 60)
    y -= 6
    p.setFont("Helvetica-Oblique", 9)
    #p.drawCentredString(x_centro, y * mm, "— Separa aquí —")


# --- 3ra hoja: RECETA ---
def dibujar_receta(p, *, ancho_mm=80, alto_mm=270, cliente=None, telefono=None,
                   fecha_emision=None, vendedor=None, receta=None):
    """
    Dibuja la hoja de RECETA. 'receta' es un dict con campos:
    - esf_lejos_OD, cil_lejos_OD, eje_lejos_OD, DIP_lejos_OD, Add_lejos_OD, AV_lejos_OD
    - esf_lejos_OI, cil_lejos_OI, eje_lejos_OI, DIP_lejos_OI, Add_lejos_OI, AV_lejos_OI
    - esf_cerca_OD, cil_cerca_OD, eje_cerca_OD, DIP_cerca_OD, AV_cerca_OD
    - esf_cerca_OI, cil_cerca_OI, eje_cerca_OI, DIP_cerca_OI, AV_cerca_OI
    (puedes enviar solo “lejos” si no hay “cerca”)
    """
#    p.showPage()  # nueva página
    if receta is None:
        receta = {}

    x_izq = 6
    x_centro = (ancho_mm / 2) * mm
    y = 264

    # Título
    p.setFont("Helvetica-Bold", 12)
    p.drawCentredString(x_centro, y * mm, "RECETA ")
    y -= 8

    p.setFont("Helvetica", 9)
    if cliente:
        p.drawString(x_izq * mm, y * mm, f"Cliente: {cliente}")
        y -= 5
    if telefono:
        #p.drawString(x_izq * mm, y * mm, f"Teléfono: {telefono}")
        y -= 5
    if fecha_emision:
        p.drawString(x_izq * mm, y * mm, f"Fecha de emisión: {fecha_emision}")
        y -= 5
    if vendedor:
        #p.drawString(x_izq * mm, y * mm, f"Optometrista / Vendedor: {vendedor}")
        y -= 6

    # Línea
    p.drawString(x_izq * mm, y * mm, "-" * 60)
    y -= 6

    # Tabla (LEJOS)
    p.setFont("Helvetica-Bold", 10)
    p.drawString(x_izq * mm, y * mm, "Visión de Lejos")
    y -= 6
    p.setFont("Helvetica", 9)

    # Cabeceras
    headers = ["", "Esf", "Cil", "Eje", "DIP", "Add", "AV"]
    col_x = [x_izq, x_izq+10, x_izq+20, x_izq+30, x_izq+40, x_izq+50, x_izq+60]  # mm aprox en rollo 80/90mm
    for i, h in enumerate(headers):
        p.drawString(col_x[i] * mm, y * mm, h)
    y -= 5

    # Fila OD lejos
    def formato_signo(valor):
        try:
            num = float(valor)

            if num > 0:
                return f"+{num:.2f}"
            elif num < 0:
                return f"{num:.2f}"
            else:
                return "0.00"

        except:
            return str(valor)    

    def formato_cilindro_eje(valor):
        if valor is None or str(valor).strip() == "":
            return "0"
        try:
            if float(str(valor).replace(",", ".")) == 0:
                return "0"
        except (ValueError, TypeError):
            pass
        return str(valor)

    fila_OD = [
        "OD",
        formato_signo(receta.get("esf_lejos_OD", "")),
        formato_signo(receta.get("cil_lejos_OD", "")),
        formato_cilindro_eje(receta.get("eje_lejos_OD", "")),
        receta.get("DIP_lejos_OD", ""),
        receta.get("Add_lejos_OD", ""),
        receta.get("AV_lejos_OD", ""),
    ]
    for i, val in enumerate(fila_OD):
        p.drawString(col_x[i] * mm, y * mm, str(val))
    y -= 5

    # Fila OI lejos
    fila_OI = [
        "OI",
        formato_signo(receta.get("esf_lejos_OI", "")),
        formato_signo(receta.get("cil_lejos_OI", "")),
        formato_cilindro_eje(receta.get("eje_lejos_OI", "")),
        receta.get("DIP_lejos_OI", ""),
        receta.get("Add_lejos_OI", ""),
        receta.get("AV_lejos_OI", ""),
    ]
    for i, val in enumerate(fila_OI):
        p.drawString(col_x[i] * mm, y * mm, str(val))
    y -= 6

    # Si hay CERCA, dibuja tabla de cerca
    tiene_cerca = any(receta.get(k) for k in [
        "esf_cerca_OD","cil_cerca_OD","eje_cerca_OD","DIP_cerca_OD","AV_cerca_OD",
        "esf_cerca_OI","cil_cerca_OI","eje_cerca_OI","DIP_cerca_OI","AV_cerca_OI",
    ])
    if tiene_cerca:
        p.setFont("Helvetica-Bold", 9)
        p.drawString(x_izq * mm, y * mm, "Visión de Cerca")
        y -= 6
        p.setFont("Helvetica", 9)
        headers_c = ["","Esf", "Cil", "Eje", "DIP", "AV"]
        colc_x = [x_izq, x_izq+10, x_izq+20, x_izq+30, x_izq+40, x_izq+50]
        for i, h in enumerate(headers_c):
            p.drawString(colc_x[i] * mm, y * mm, h)
        y -= 5

        fila_ODc = [
            "OD",
            formato_signo(receta.get("esf_cerca_OD", "")),
            formato_signo(receta.get("cil_cerca_OD", "")),
            formato_cilindro_eje(receta.get("eje_cerca_OD", "")),
            receta.get("DIP_cerca_OD", ""),
            receta.get("AV_cerca_OD", ""),
        ]
        for i, val in enumerate(fila_ODc):
            p.drawString(colc_x[i] * mm, y * mm, str(val))
        y -= 5

        fila_OIc = [
            "OI",
            formato_signo(receta.get("esf_cerca_OI", "")),
            formato_signo(receta.get("cil_cerca_OI", "")),
            formato_cilindro_eje(receta.get("eje_cerca_OI", "")),
            receta.get("DIP_cerca_OI", ""),
            receta.get("AV_cerca_OI", ""),
        ]
        for i, val in enumerate(fila_OIc):
            p.drawString(colc_x[i] * mm, y * mm, str(val))
        y -= 6

    # Observaciones y firma
    p.drawString(x_izq * mm, y * mm, "-" * 60); y -= 6
    p.setFont("Helvetica-Bold", 9); p.drawString(x_izq * mm, y * mm, "Observaciones:"); y -= 20
    p.setFont("Helvetica", 9)
    p.drawString((x_izq+2) * mm, (y+14) * mm, "____________________________")
    p.drawString((x_izq+2) * mm, (y+6)  * mm,  "____________________________")
    y -= 14

    # Línea de corte al final de la hoja RECETA
    p.drawString(x_izq * mm, y * mm, "-" * 60); y -= 6
    p.setFont("Helvetica-Oblique", 9)
    #p.drawCentredString(x_centro, y * mm, "— Separa aquí —")
    p.showPage()  # corta justo aquí


@require_http_methods(["GET","POST"])
def consulta_dni(request):
    # GET: devuelve nombre por DNI
    if request.method == "GET":
        codigo = (request.GET.get("codigo") or "").strip()
        if not codigo:
            return JsonResponse({"ok": False, "error": "DNI vacío"}, status=400)

        try:
            url = f"https://api.apis.net.pe/v1/dni?numero={codigo}"
            headers = {
                "Authorization": f"Bearer {getattr(settings, 'APIS_DNI_TOKEN', '')}"
            }
            r = requests.get(url, headers=headers, timeout=8)
            if r.status_code == 200:
                d = r.json() or {}
                # API suele devolver: nombres, apellidoPaterno, apellidoMaterno
                nombres = (d.get("nombres") or "").strip()
                ap = (d.get("apellidoPaterno") or "").strip()
                am = (d.get("apellidoMaterno") or "").strip()
                nombre_completo = " ".join(x for x in [nombres, ap, am] if x).strip()
                return JsonResponse({"ok": True, "nombre": nombre_completo})
            return JsonResponse({"ok": False, "error": f"API {r.status_code}"}, status=502)
        except Exception as e:
            return JsonResponse({"ok": False, "error": str(e)}, status=500)

    # POST: crea un cliente (opcional, por si la quieres usar aquí)
    form = ClienteForm(request.POST)
    if form.is_valid():
        form.save()
        return redirect("registrar_cliente")
    return render(request, "core/registro_ventas.html", {
        "cliente_form": form,
        "medida_form": MedidaVistaForm(),
        "tipo_lunas_form": TipoLunasForm(),
    })




# ============================================================
# COMPRAS DE MERCADERÍA
#
# Al guardar una compra:
#   1. se registran los productos y el detalle,
#   2. se recalcula el Kardex,
#   3. se genera el asiento contable con la forma de pago e IGV.
# Si algo falla, no se guarda nada (la compra y su asiento
# siempre van juntos).
# ============================================================

TIPOS_PRODUCTO_VALIDOS = {valor for valor, _ in Producto.TIPO_CHOICES}


class _CompraNoValida(Exception):
    def __init__(self, errores):
        super().__init__("compra no válida")
        self.errores = errores


def _decimal_formulario(texto):
    try:
        return Decimal(str(texto or "0").replace(",", ".").strip() or "0")
    except Exception:
        return None


def _leer_filas_compra(post):
    """
    Lee las filas del detalle. Devuelve (filas_validas,
    filas_para_formulario, errores).
    """

    columnas = {
        "cod": post.getlist("cod[]"),
        "descripcion": post.getlist("descripcion[]"),
        "tipo": post.getlist("tipo[]"),
        "precio_compra": post.getlist("precio_compra[]"),
        "precio_venta": post.getlist("precio_venta[]"),
        "cantidad": post.getlist("cantidad[]"),
    }

    total_filas = max((len(valores) for valores in columnas.values()), default=0)

    def valor(nombre, indice):
        valores = columnas[nombre]
        return valores[indice].strip() if indice < len(valores) else ""

    filas = []
    filas_formulario = []
    errores = []

    for indice in range(total_filas):

        crudo = {nombre: valor(nombre, indice) for nombre in columnas}

        if not crudo["cod"]:
            continue

        filas_formulario.append(crudo)

        etiqueta = f"Fila {len(filas_formulario)} ({crudo['cod']})"

        pc = _decimal_formulario(crudo["precio_compra"])
        pv = _decimal_formulario(crudo["precio_venta"])
        cant = _decimal_formulario(crudo["cantidad"])

        if pc is None or pv is None or cant is None:
            errores.append(f"{etiqueta}: hay un número mal escrito.")
            continue

        if cant <= 0:
            errores.append(f"{etiqueta}: la cantidad debe ser mayor que cero.")
            continue

        if pc <= 0:
            errores.append(f"{etiqueta}: el precio de compra debe ser mayor que cero.")
            continue

        tipo = crudo["tipo"]

        if tipo and tipo not in TIPOS_PRODUCTO_VALIDOS:
            errores.append(f"{etiqueta}: el tipo «{tipo}» no es válido.")
            continue

        if not tipo:
            existente = Producto.objects.filter(cod=crudo["cod"]).first()
            if not existente or not existente.tipo:
                errores.append(
                    f"{etiqueta}: indique el tipo de producto; "
                    "contabilidad lo necesita para saber la cuenta de inventario."
                )
                continue

        filas.append({
            "cod": crudo["cod"],
            "descripcion": crudo["descripcion"],
            "tipo": tipo,
            "pc": pc.quantize(Decimal("0.01")),
            "pv": pv.quantize(Decimal("0.01")),
            "cant": cant.quantize(Decimal("0.01")),
            # Se calcula aquí; no se confía en el navegador.
            "sub": (cant * pc).quantize(Decimal("0.01")),
        })

    if not filas_formulario:
        errores.append("Agregue al menos un producto.")

    return filas, filas_formulario, errores


def _contexto_registro_compra(compra_form, filas_formulario, datos_condicion):
    from contabilidad.compras_mercaderia import (
        cuentas_caja_banco,
        cuentas_proveedores,
    )
    from contabilidad.models import CompraMercaderia

    return {
        "compra_form": compra_form,
        "filas": filas_formulario or [{}],
        "tipos_producto": Producto.TIPO_CHOICES,
        "datos": datos_condicion,
        "formas_pago": CompraMercaderia.FormaPago.choices,
        "cuentas_pago": cuentas_caja_banco(),
        "cuentas_proveedor": cuentas_proveedores(),
    }


@role_required("ADMIN", "SUPERVISOR")
def registrar_compra(request):

    from contabilidad.compras_mercaderia import (
        contabilizar_compra_mercaderia,
        leer_datos_condicion,
        preparar_condicion_compra,
    )

    datos_condicion = {
        "forma_pago": "EFECTIVO",
        "usa_credito_fiscal": "1",
        "precios_incluyen_igv": "1",
        "monto_pagado": "",
        "fecha_pago": "",
        "cuenta_pago": "",
        "cuenta_proveedor": "",
        "fecha_vencimiento": "",
        "observacion": "",
    }

    filas_formulario = []

    if request.method == 'POST':

        compra_form = CompraForm(request.POST)
        datos_condicion = leer_datos_condicion(request.POST)
        filas, filas_formulario, errores = _leer_filas_compra(request.POST)

        if compra_form.is_valid() and not errores:

            datos_compra = compra_form.cleaned_data

            if not datos_condicion["fecha_pago"]:
                datos_condicion["fecha_pago"] = datos_compra["fecha"].isoformat()

            duplicada = Compra.objects.filter(
                proveedor=datos_compra["proveedor"],
                tipo_comprobante=datos_compra["tipo_comprobante"],
                serie__iexact=datos_compra["serie"],
                numero=datos_compra["numero"],
            ).exists()

            if duplicada:
                errores.append(
                    "Ese comprobante de ese proveedor ya está registrado."
                )

        if compra_form.is_valid() and not errores:

            asiento = None

            try:
                with transaction.atomic():

                    compra = compra_form.save(commit=False)
                    compra.total = sum(
                        (fila["sub"] for fila in filas),
                        Decimal("0.00"),
                    )
                    compra.save()

                    productos_afectados = set()

                    for fila in filas:

                        producto, creado = Producto.objects.get_or_create(
                            cod=fila["cod"],
                            defaults={
                                'descripcion': fila["descripcion"],
                                'tipo': fila["tipo"] or None,
                                'precio_compra': fila["pc"],
                                'precio_venta': fila["pv"],
                                # El stock lo calcula el Kardex.
                                'stock': 0,
                            }
                        )

                        if not creado:
                            producto.descripcion = fila["descripcion"] or producto.descripcion
                            producto.precio_compra = fila["pc"]
                            producto.precio_venta = fila["pv"]
                            campos = ["descripcion", "precio_compra", "precio_venta"]
                            if fila["tipo"]:
                                producto.tipo = fila["tipo"]
                                campos.append("tipo")
                            producto.save(update_fields=campos)

                        productos_afectados.add(producto.id)

                        DetalleCompra.objects.create(
                            compra=compra,
                            producto=producto,
                            cantidad=fila["cant"],
                            precio_compra=fila["pc"],
                            precio_venta=fila["pv"],
                            subtotal=fila["sub"],
                        )

                    if compra.tipo_comprobante == "NC":
                        # Las NC de proveedor no se contabilizan aquí
                        # (requieren asiento manual) y no suman stock.
                        for producto in Producto.objects.filter(id__in=productos_afectados):
                            recalcular_kardex_producto(producto)

                    else:
                        condicion, errores_condicion = preparar_condicion_compra(
                            compra,
                            datos_condicion,
                        )

                        if errores_condicion:
                            raise _CompraNoValida(errores_condicion)

                        condicion.save()

                        # Genera el asiento y recalcula el Kardex
                        # (con el costo sin IGV si corresponde).
                        asiento = contabilizar_compra_mercaderia(condicion)

            except _CompraNoValida as error:
                errores.extend(error.errores)

            except ValidationError as error:
                if hasattr(error, "message_dict"):
                    for mensajes in error.message_dict.values():
                        errores.extend(mensajes)
                else:
                    errores.extend(error.messages)

            else:
                if asiento:
                    messages.success(
                        request,
                        f"Compra {compra} registrada y contabilizada "
                        f"(asiento N.° {asiento.numero} de {asiento.periodo}).",
                    )
                else:
                    messages.warning(
                        request,
                        f"Nota de crédito {compra} registrada. Su asiento "
                        "contable debe registrarse manualmente.",
                    )

                return redirect('lista_compras')

        for error in errores:
            messages.error(request, error)

    else:
        compra_form = CompraForm(initial={"fecha": timezone.localdate()})

    return render(
        request,
        'core/registro_compra.html',
        _contexto_registro_compra(compra_form, filas_formulario, datos_condicion),
    )


@role_required("ADMIN", "SUPERVISOR")
def crear_proveedor(request):
    if request.method == 'POST':
        form = ProveedorForm(request.POST)
        if form.is_valid():
            form.save()
            # después de crear el proveedor, regresas a la compra
            return redirect('registrar_compra')
    else:
        form = ProveedorForm()

    return render(request, 'core/crear_proveedor.html', {
        'form': form
    })

@role_required("ADMIN", "SUPERVISOR")
def lista_compras(request):
    compras = Compra.objects.select_related('proveedor', 'condicion_contable').order_by('-fecha', '-id')
    return render(request, 'core/lista_compras.html', {
        'compras': compras
    })

def _compra_contabilizada(compra):
    from contabilidad.models import CompraMercaderia

    return CompraMercaderia.objects.filter(
        compra=compra,
        estado=CompraMercaderia.Estado.CONTABILIZADA,
    ).exists()


MENSAJE_COMPRA_CONTABILIZADA = (
    "Esta compra ya está contabilizada y no se puede modificar ni "
    "eliminar desde aquí. Si hay un error, anule su asiento en "
    "contabilidad y regístrela de nuevo."
)


@role_required("ADMIN", "SUPERVISOR")
def editar_compra(request, compra_id):
    compra = get_object_or_404(Compra, id=compra_id)

    if _compra_contabilizada(compra):
        messages.error(request, MENSAJE_COMPRA_CONTABILIZADA)
        return redirect('lista_compras')

    if request.method == 'POST':
        form = CompraForm(request.POST, instance=compra)
        if form.is_valid():
            with transaction.atomic():
                form.save()
                # La fecha puede haber cambiado: reordenar el Kardex.
                for detalle in compra.detalles.select_related("producto"):
                    recalcular_kardex_producto(detalle.producto)
            messages.success(request, 'Compra actualizada correctamente.')
            return redirect('lista_compras')
    else:
        form = CompraForm(instance=compra)

    return render(request, 'core/editar_compra.html', {
        'form': form,
        'compra': compra,
    })


@role_required("ADMIN", "SUPERVISOR")
def eliminar_compra(request, compra_id):
    compra = get_object_or_404(Compra, id=compra_id)

    if _compra_contabilizada(compra):
        messages.error(request, MENSAJE_COMPRA_CONTABILIZADA)
        return redirect('lista_compras')

    if request.method == 'POST':
        from contabilidad.models import CompraMercaderia

        with transaction.atomic():
            productos = [detalle.producto for detalle in compra.detalles.select_related("producto")]

            # Condición contable en borrador (sin asiento), si existe.
            CompraMercaderia.objects.filter(compra=compra).delete()

            compra.delete()

            # El stock sale del Kardex, no de restas manuales.
            for producto in set(productos):
                recalcular_kardex_producto(producto)

        messages.success(request, 'Compra eliminada correctamente.')
        return redirect('lista_compras')

    return render(request, 'core/confirmar_eliminar_compra.html', {
        'compra': compra
    })


@role_required("ADMIN", "SUPERVISOR")
def lista_detalles_compra(request):
    detalles = DetalleCompra.objects.select_related('compra', 'producto', 'compra__proveedor').order_by('-compra__fecha', '-id')
    return render(request, 'core/lista_detalles_compra.html', {
        'detalles': detalles
    })


def _actualizar_total_compra(compra):
    compra.total = (
        compra.detalles.aggregate(total=Sum("subtotal"))["total"]
        or Decimal("0.00")
    )
    compra.save(update_fields=["total"])


@role_required("ADMIN", "SUPERVISOR")
def editar_detalle_compra(request, detalle_id):
    detalle = get_object_or_404(DetalleCompra, id=detalle_id)
    compra = detalle.compra

    if _compra_contabilizada(compra):
        messages.error(request, MENSAJE_COMPRA_CONTABILIZADA)
        return redirect('lista_detalles_compra')

    producto_anterior = detalle.producto

    if request.method == 'POST':
        form = DetalleCompraForm(request.POST, instance=detalle)
        if form.is_valid():
            with transaction.atomic():
                detalle_modificado = form.save(commit=False)
                detalle_modificado.subtotal = (
                    Decimal(detalle_modificado.cantidad or 0)
                    * Decimal(detalle_modificado.precio_compra or 0)
                ).quantize(Decimal("0.01"))
                detalle_modificado.save()

                _actualizar_total_compra(compra)

                for producto in {producto_anterior, detalle_modificado.producto}:
                    recalcular_kardex_producto(producto)

            messages.success(request, 'Detalle de compra actualizado correctamente.')
            return redirect('lista_detalles_compra')
    else:
        form = DetalleCompraForm(instance=detalle)

    return render(request, 'core/editar_detalle_compra.html', {
        'form': form,
        'detalle': detalle,
        'compra': compra,
    })


@role_required("ADMIN", "SUPERVISOR")
def eliminar_detalle_compra(request, detalle_id):
    detalle = get_object_or_404(DetalleCompra, id=detalle_id)
    compra = detalle.compra

    if _compra_contabilizada(compra):
        messages.error(request, MENSAJE_COMPRA_CONTABILIZADA)
        return redirect('lista_detalles_compra')

    producto = detalle.producto

    if request.method == 'POST':
        with transaction.atomic():
            detalle.delete()
            _actualizar_total_compra(compra)
            recalcular_kardex_producto(producto)

        messages.success(request, 'Detalle de compra eliminado correctamente.')
        return redirect('lista_detalles_compra')

    return render(request, 'core/confirmar_eliminar_detalle_compra.html', {
        'detalle': detalle,
        'compra': compra,
    })


@require_GET
@role_required("ADMIN", "SUPERVISOR", "TALLER", "CAJA","VENDEDOR")
def buscar_clientes_por_dni(request):
    texto = request.GET.get("q", "").strip()

    if not texto:
        return JsonResponse([], safe=False)

    clientes = (
        Cliente.objects
        .filter(DNI__icontains=texto)
        .order_by("DNI")[:10]
    )

    resultados = []

    for cliente in clientes:
        resultados.append({
            "id": cliente.id,
            "dni": cliente.DNI or "",
            "nombre": cliente.nombre or "",
            "telefono": cliente.telefono or "",
            "edad": cliente.Edad or "",
        })

    return JsonResponse(resultados, safe=False)
    
@role_required("ADMIN", "SUPERVISOR", "CAJA","VENDEDOR")
def lista_clientes(request):
    clientes = Cliente.objects.all().order_by('-id')

    dni = request.GET.get('dni')
    nombre = request.GET.get('nombre')
    fecha = request.GET.get('fecha')  # YYYY-MM-DD

    # FILTRO POR DNI
    if dni:
        clientes = clientes.filter(DNI__icontains=dni)

    # FILTRO POR NOMBRE
    if nombre:
        clientes = clientes.filter(nombre__icontains=nombre)

    # ✅ FILTRO POR FECHA (SIN __date)
    if fecha:
        try:
            fecha_obj = datetime.strptime(fecha, "%Y-%m-%d").date()
            clientes = clientes.filter(fecha_registro=fecha_obj)
        except ValueError:
            pass

    # Paginación: hay casi 10 mil clientes; cargarlos todos hacía lenta la página.
    from core.paginacion import paginar
    pagina, filtros = paginar(request, clientes, 50)

    return render(request, 'core/lista_clientes.html', {
        'clientes': pagina,
        'pagina': pagina,
        'filtros': filtros,
    })

@role_required("ADMIN", "SUPERVISOR", "CAJA","VENDEDOR")
def crear_cliente(request):
    if request.method == 'POST':
        form = ClienteForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'Cliente registrado correctamente.')
            return redirect('lista_clientes')
    else:
        form = ClienteForm()
    return render(request, 'core/editar_cliente.html', {
        'form': form,
        'titulo': 'Nuevo Clientes',
    })

@role_required("ADMIN", "SUPERVISOR", "CAJA","VENDEDOR")
def editar_cliente(request, cliente_id):
    cliente = get_object_or_404(Cliente, id=cliente_id)

    if request.method == 'POST':
        form = ClienteForm(request.POST, instance=cliente)

        if form.is_valid():
            form.save()
            messages.success(request, 'Cliente actualizado correctamente.')
            return redirect('lista_clientes')
        else:
            print(form.errors)

    else:
        form = ClienteForm(instance=cliente)

    return render(request, 'core/editar_cliente.html', {
        'form': form,
        'cliente': cliente,
        'titulo': f'Editar Cliente: {cliente.nombre}',
    })

@transaction.atomic
@role_required("ADMIN")
def eliminar_cliente(request, cliente_id):
    cliente = get_object_or_404(Cliente, id=cliente_id)

    if request.method == 'POST':
        nombre = cliente.nombre
        cliente.delete()
        messages.success(request, f'Cliente "{nombre}" eliminado correctamente.')
        return redirect('lista_clientes')

    return render(request, 'core/confirmar_eliminar_cliente.html', {
        'cliente': cliente
    })
@role_required("ADMIN", "SUPERVISOR", "CAJA","VENDEDOR")
def cliente_historial(request, cliente_id):
    cliente = get_object_or_404(Cliente, id=cliente_id)

    medidas = MedidaVista.objects.filter(cliente=cliente).order_by(F('fecha_registro').desc(nulls_last=True), '-id')
    ticket_ventas = TicketVenta.objects.filter(cliente=cliente).order_by('-fecha_emision', '-id')
    ventas = Venta.objects.filter(cliente=cliente).order_by('-fecha', '-id')

    return render(request, 'core/cliente_historial.html', {
        'cliente': cliente,
        'medidas': medidas,
        'ticket_ventas': ticket_ventas,
        'ventas': ventas,
    })

class EditarMedidaVistaForm(forms.ModelForm):

    class Meta:
        model = MedidaVista

        fields = [
            'fecha_registro',
            'Optometra',

            'esf_lejos_OD',
            'cil_lejos_OD',
            'eje_lejos_OD',
            'DIP_lejos_OD',
            'Add_lejos_OD',
            'AV_lejos_OD',

            'esf_lejos_OI',
            'cil_lejos_OI',
            'eje_lejos_OI',
            'DIP_lejos_OI',
            'Add_lejos_OI',
            'AV_lejos_OI',

            'esf_cerca_OD',
            'cil_cerca_OD',
            'eje_cerca_OD',
            'DIP_cerca_OD',
            'AV_cerca_OD',

            'esf_cerca_OI',
            'cil_cerca_OI',
            'eje_cerca_OI',
            'DIP_cerca_OI',
            'AV_cerca_OI',

            'descripcion',
        ]

        widgets = {
            'fecha_registro': forms.DateInput(
                format='%Y-%m-%d',
                attrs={
                    'type': 'date',
                    'class': 'form-control'
                }
            ),
            'Optometra': forms.TextInput(
                attrs={'class': 'form-control'}
            ),
            'descripcion': forms.Textarea(
                attrs={
                    'class': 'form-control',
                    'rows': 2
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields['fecha_registro'].input_formats = [
            '%Y-%m-%d'
        ]

        for nombre, campo in self.fields.items():
            if nombre not in [
                'fecha_registro',
                'Optometra',
                'descripcion'
            ]:
                campo.widget.attrs.update({
                    'class': 'form-control form-control-sm text-center'
                })


@role_required("ADMIN", "SUPERVISOR", "CAJA", "VENDEDOR")
def editar_medida_vista(request, cliente_id, medida_id):

    cliente = get_object_or_404(Cliente, pk=cliente_id)

    medida = get_object_or_404(
        MedidaVista,
        pk=medida_id,
        cliente=cliente
    )

    es_ajax = (
        request.headers.get('X-Requested-With')
        == 'XMLHttpRequest'
    )

    if request.method == 'POST':

        formulario = EditarMedidaVistaForm(
            request.POST,
            instance=medida
        )

        if formulario.is_valid():

            formulario.save()

            if es_ajax:
                return JsonResponse({'ok': True})

            messages.success(
                request,
                'Medida de vista actualizada correctamente.'
            )

            return redirect(
                'cliente_historial',
                cliente_id=cliente.id
            )

    else:
        formulario = EditarMedidaVistaForm(
            instance=medida
        )

    contexto = {
        'cliente': cliente,
        'medida': medida,
        'formulario': formulario,
    }

    if es_ajax:

        html = render_to_string(
            'core/editar_medida_vista_modal.html',
            contexto,
            request=request
        )

        if request.method == 'POST':
            return JsonResponse({
                'ok': False,
                'html': html
            }, status=200)

        return HttpResponse(html)

    return render(
        request,
        'core/editar_medida_vista.html',
        contexto
    )


@require_POST
@role_required("ADMIN", "SUPERVISOR", "CAJA", "VENDEDOR")
def eliminar_medida_vista(request, cliente_id, medida_id):

    cliente = get_object_or_404(Cliente, pk=cliente_id)

    medida = get_object_or_404(
        MedidaVista,
        pk=medida_id,
        cliente=cliente
    )

    medida.delete()

    if (
        request.headers.get('X-Requested-With')
        == 'XMLHttpRequest'
    ):
        return JsonResponse({'ok': True})

    messages.success(
        request,
        'Medida de vista eliminada correctamente.'
    )

    return redirect(
        'cliente_historial',
        cliente_id=cliente.id
    )


@role_required("ADMIN", "SUPERVISOR", "CAJA","VENDEDOR")
def consulta_dni(request):
    dni = request.GET.get('dni')
    if not dni:
        return JsonResponse({'nombre': '', 'error': 'DNI requerido'}, status=400)

    url = f"https://api.apis.net.pe/v1/dni?numero={dni}"
    headers = {
        # mejor guarda el token en settings.APIS_NET_PE_TOKEN
        'Authorization': 'Bearer tu_token_de_seguridad'
        # 'Authorization': f'Bearer {settings.APIS_NET_PE_TOKEN}'
    }

    try:
        response = requests.get(url, headers=headers, timeout=5)
    except requests.RequestException:
        return JsonResponse({'nombre': '', 'error': 'Error de conexión'}, status=500)

    if response.status_code == 200:
        data = response.json()
        # adapta según el JSON real de la API (ejemplo típico):
        # nombres, apellidoPaterno, apellidoMaterno
        nombre = data.get('nombre') or data.get('nombres')  # por si cambia la clave
        apellido_p = data.get('apellidoPaterno', '')
        apellido_m = data.get('apellidoMaterno', '')
        nombre_completo = " ".join(
            x for x in [nombre] if x
        )

        return JsonResponse({'nombre': nombre_completo})
    else:
        return JsonResponse({'nombre': '', 'error': 'DNI no encontrado'}, status=404)

@role_required("ADMIN", "SUPERVISOR", "CAJA","VENDEDOR")
def buscar_clientes(request):
    term = request.GET.get('term', '')  # jQuery UI envía 'term'
    clientes = Cliente.objects.filter(DNI__icontains=term)[:10]

    resultados = []
    for c in clientes:
        resultados.append({
            "label": f"{c.DNI} - {c.nombre}",  # lo que se muestra en la lista
            "value": c.DNI,                    # lo que se pone en el input
            "nombre": c.nombre,
            "telefono": c.telefono,
            "id": c.id,
        })

    return JsonResponse(resultados, safe=False)


@role_required("ADMIN", "SUPERVISOR", "CAJA","VENDEDOR")
def ultima_medida_cliente(request):
    cliente_id = request.GET.get('cliente_id')

    if not cliente_id:
        return JsonResponse({'existe': False, 'error': 'cliente_id requerido'})

    medida = (
        MedidaVista.objects
            .filter(cliente_id=cliente_id)
            .order_by(F('fecha_registro').desc(nulls_last=True), "-id")
            .first()
    )

    if not medida:
        return JsonResponse({'existe': False})

    data = {
        'existe': True,

        # CAMPO 1: LEJOS OD
        'esf_lejos_OD': medida.esf_lejos_OD,
        'cil_lejos_OD': medida.cil_lejos_OD,
        'eje_lejos_OD': medida.eje_lejos_OD,
        'DIP_lejos_OD': medida.DIP_lejos_OD,
        #'Add_lejos_OD': medida.Add_lejos_OD,
        'AV_lejos_OD': medida.AV_lejos_OD,
        
        # CAMPO 2: LEJOS OI
        'esf_lejos_OI': medida.esf_lejos_OI,
        'cil_lejos_OI': medida.cil_lejos_OI,
        'eje_lejos_OI': medida.eje_lejos_OI,
        'DIP_lejos_OI': medida.DIP_lejos_OI,
        'Add_lejos_OI': medida.Add_lejos_OI,
        'AV_lejos_OI': medida.AV_lejos_OI,


        # CAMPO 3: ADD (OD)
        'Add_lejos_OD': medida.Add_lejos_OD,

        # CAMPO 4: DESCRIPCIÓN / OBSERVACIONES
        'descripcion': medida.descripcion or "",
    }

    return JsonResponse(data)

@role_required("ADMIN", "SUPERVISOR", "CAJA","VENDEDOR")
def buscar_medidas(request):
    """
    Endpoint para jQuery UI Autocomplete.
    Busca en MedidaVista por DNI o nombre del cliente
    y devuelve una lista de recetas recientes.
    """
    term = request.GET.get("term", "").strip()
    resultados = []

    if term:
        qs = (
            MedidaVista.objects
            .select_related("cliente")
            .filter(
                Q(cliente__DNI__icontains=term) |
                Q(cliente__nombre__icontains=term)
            )
            .order_by(F("fecha_registro").desc(nulls_last=True), "-id")[:20]
        )

        for medida in qs:
            c = medida.cliente
            label = f"{c.DNI or ''} - {c.nombre} · {medida.fecha_registro.strftime('%d/%m/%Y') if medida.fecha_registro else 'sin fecha'}"
            resultados.append({
                "label": label,
                "value": label,
                "medida_id": medida.id,
                "cliente_id": c.id,
                "dni": c.DNI,
                "nombre": c.nombre,
                "telefono": c.telefono,
                "edad": c.Edad,
            })

    return JsonResponse(resultados, safe=False)

@role_required("ADMIN", "SUPERVISOR", "CAJA","VENDEDOR")
def medida_detalle(request, medida_id):
    """
    Devuelve todos los campos de la medida para
    rellenar la receta en la venta.
    """
    medida = get_object_or_404(MedidaVista, pk=medida_id)
    c = medida.cliente

    def to_number(x):
        return float(x) if x is not None else None

    data = {
        "medida_id": medida.id,
        "cliente_id": c.id,
        "dni": c.DNI,
        "nombre": c.nombre,
        "telefono": c.telefono,
        "edad": c.Edad,
        "descripcion": medida.descripcion,

        "esf_lejos_OD": to_number(medida.esf_lejos_OD),
        "cil_lejos_OD": to_number(medida.cil_lejos_OD),
        "eje_lejos_OD": to_number(medida.eje_lejos_OD),
        "DIP_lejos_OD": to_number(medida.DIP_lejos_OD),
        "Add_lejos_OD": to_number(medida.Add_lejos_OD),
        "AV_lejos_OD": medida.AV_lejos_OD,

        "esf_lejos_OI": to_number(medida.esf_lejos_OI),
        "cil_lejos_OI": to_number(medida.cil_lejos_OI),
        "eje_lejos_OI": to_number(medida.eje_lejos_OI),
        "DIP_lejos_OI": to_number(medida.DIP_lejos_OI),
        "Add_lejos_OI": to_number(medida.Add_lejos_OI),
        "AV_lejos_OI": medida.AV_lejos_OI,

        "esf_cerca_OD": to_number(medida.esf_cerca_OD),
        "cil_cerca_OD": to_number(medida.cil_cerca_OD),
        "eje_cerca_OD": to_number(medida.eje_cerca_OD),
        "DIP_cerca_OD": to_number(medida.DIP_cerca_OD),
        "AV_cerca_OD": medida.AV_cerca_OD,

        "esf_cerca_OI": to_number(medida.esf_cerca_OI),
        "cil_cerca_OI": to_number(medida.cil_cerca_OI),
        "eje_cerca_OI": to_number(medida.eje_cerca_OI),
        "DIP_cerca_OI": to_number(medida.DIP_cerca_OI),
        "AV_cerca_OI": medida.AV_cerca_OI,
    }
    return JsonResponse(data)

@role_required("ADMIN", "SUPERVISOR", "CAJA","VENDEDOR")
def ultimas_medidas(request):
    """
    Devuelve las 10 MedidaVista más recientes
    para llenar la lista desplegable.
    """
    qs = (
        MedidaVista.objects
        .select_related("cliente")
        .order_by(F("fecha_registro").desc(nulls_last=True), "-id")[:9]
    )

    resultados = []
    for medida in qs:
        c = medida.cliente
        label = f"{c.DNI or ''} - {c.nombre} · {medida.fecha_registro.strftime('%d/%m/%Y') if medida.fecha_registro else 'sin fecha'}"

        resultados.append({
            "medida_id": medida.id,
            "cliente_id": c.id,
            "label": label,
            "dni": c.DNI,
            "nombre": c.nombre,
            "telefono": c.telefono,
            "edad": c.Edad,
          })

    return JsonResponse(resultados, safe=False)

@role_required("ADMIN", "SUPERVISOR", "CAJA","VENDEDOR")
def ticket_detalle(request, numero):
    ticket = get_object_or_404(TicketVenta, numero=numero)
    detalles = DetalleTicketVenta.objects.filter(ticket_numero=ticket)

    return render(request, "core/ticket_detalle.html", {
        "ticket": ticket,
        "detalles": detalles,
    })

def _wrap_text(pdf, text, max_width_pt, font_name="Helvetica", font_size=10):
    """
    Envuelve texto a varias líneas para que no exceda max_width_pt (puntos).
    Incluye fallback para cortar palabras largas sin espacios.
    """
    if text is None:
        text = ""
    text = str(text)

    pdf.setFont(font_name, font_size)

    words = text.split()
    lines = []
    current = ""

    for w in words:
        test = (current + " " + w).strip()
        if pdf.stringWidth(test, font_name, font_size) <= max_width_pt:
            current = test
        else:
            if current:
                lines.append(current)
            current = w

    if current:
        lines.append(current)

    # Fallback: cortar por caracteres si una palabra/línea queda muy larga
    fixed = []
    for line in (lines or [""]):
        if pdf.stringWidth(line, font_name, font_size) <= max_width_pt:
            fixed.append(line)
        else:
            chunk = ""
            for ch in line:
                test = chunk + ch
                if pdf.stringWidth(test, font_name, font_size) <= max_width_pt:
                    chunk = test
                else:
                    if chunk:
                        fixed.append(chunk)
                    chunk = ch
            if chunk:
                fixed.append(chunk)

    return fixed or [""]

from io import BytesIO
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from reportlab.pdfgen import canvas
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from django.contrib.staticfiles import finders
import os, json, textwrap

# from core.models import TicketVenta  # <-- ajusta import
# Si tienes un modelo detalle:
# from core.models import TicketVentaDetalle

@role_required("ADMIN", "SUPERVISOR", "CAJA", "VENDEDOR")
def imprimir_ticket_pdf(request):
    buffer = BytesIO()

    # ========= AJUSTE REAL PARA TIQUETERA =========
    WIDTH_MM = 80
    HEIGHT_MM = 270
    MARGIN_MM = 3

    PAGE_W = WIDTH_MM * mm
    PAGE_H = HEIGHT_MM * mm

    LEFT_X   = MARGIN_MM * mm
    RIGHT_X  = (WIDTH_MM - MARGIN_MM) * mm
    CENTER_X = (WIDTH_MM / 2) * mm

    COL_QTY_X      = LEFT_X
    COL_DESC_X     = (MARGIN_MM + 12) * mm
    COL_SUBTOTAL_X = (WIDTH_MM - MARGIN_MM) * mm

    p = canvas.Canvas(buffer, pagesize=(PAGE_W, PAGE_H))

    # =========================
    # DATOS EMPRESA
    # =========================
    RUC_EMPRESA = "RUC: 10429550101"
    DIR_EMPRESA = "Dirección: Jr. Camaná N° 560, Cercado de Lima"
    TELS_EMPRESA = "Cel: 952305913 / 914300701"

    def wrap_text(text, max_chars=32):
        return textwrap.wrap(str(text or ""), max_chars) or [""]

    def hr(y_mm):
        y = y_mm * mm
        p.line(LEFT_X, y, RIGHT_X, y)

    # =========================
    # 1) TRAER TICKET DESDE BD
    # =========================
    ticket_id = request.GET.get("ticket_id")
    numero = request.GET.get("numero")  # en tu URL: ?numero=5 (parece ser ID)

    ticket_id = request.GET.get("ticket_id")
    numero = request.GET.get("numero")  # ✅ este es el N° de recibo (campo TicketVenta.numero)

    ticket = None
    if ticket_id:
        ticket = get_object_or_404(TicketVenta, pk=int(ticket_id))  # opcional: dejarlo por si lo usas
    elif numero:
        ticket = get_object_or_404(TicketVenta, numero=int(numero))  # ✅ BUSCAR EN COLUMNA numero

    # =========================
    # 2) ARMAR VARIABLES (BD primero; GET fallback)
    # =========================
    detalles = []
    receta_data = {}
    nombres_productos = []

    if ticket:
        # ---- Cliente ----
        cli = getattr(ticket, "cliente", None)
        cliente_nombre = (
            getattr(cli, "nombre", None)
            or getattr(cli, "nombres", None)
            or getattr(cli, "razon_social", None)
            or (str(cli) if cli else "")
        )
        cliente_telefono = getattr(cli, "telefono", "") if cli else ""

        # ---- Vendedor ----
        vend_obj = getattr(ticket, "vendedor", None) or getattr(ticket, "usuario", None)
        if vend_obj:
            vendedor = (
                getattr(vend_obj, "get_full_name", lambda: "")()  # si es User
                or getattr(vend_obj, "username", "")
                or str(vend_obj)
            )
        else:
            vendedor = ""

        # ---- Fecha de emisión ----
        fecha_dt = (
            getattr(ticket, "fecha_emision", None)
            or getattr(ticket, "fecha_registro", None)
            or getattr(ticket, "created_at", None)
        )
        if isinstance(fecha_dt, datetime):
            fecha_sistema = fecha_dt.strftime("%d/%m/%Y")
        elif isinstance(fecha_dt, date):
            fecha_sistema = fecha_dt.strftime("%d/%m/%Y")
        else:
            fecha_sistema = timezone.now().strftime("%d/%m/%Y")

        # ✅ Hora de emisión (TimeField auto_now_add)
        he = getattr(ticket, "hora_emision", None)
        if he:
            hora_sistema = he.strftime("%H:%M")
        else:
            hora_sistema = timezone.now().strftime("%H:%M")

        # ---- Fecha de entrega ----
        fe = getattr(ticket, "fecha_entrega", None)
        if isinstance(fe, datetime):
            fecha_entrega = fe.strftime("%d/%m/%Y")
        elif isinstance(fe, date):
            fecha_entrega = fe.strftime("%d/%m/%Y")
        elif isinstance(fe, str) and fe.strip():
            fecha_entrega = fe.strip()
        else:
            fecha_entrega = timezone.now().strftime("%d/%m/%Y")

        # ✅ Hora de entrega (CharField)
        hora_entrega = (getattr(ticket, "hora_entrega", "") or "").strip()
        if not hora_entrega:
            hora_entrega = "--:--"

        # ---- Totales/pagos (ajusta si tus campos se llaman distinto) ----
        a_cuenta = f"{float(getattr(ticket, 'a_cuenta', 0) or 0):.2f}"
        saldo    = f"{float(getattr(ticket, 'saldo', 0) or 0):.2f}"
        puntos_ic_val = getattr(ticket, "puntos_ic", None)

        # ---- Número ticket ----
        numero_formateado = f"{int(ticket.numero):06d}"  # ✅ mostrar el correlativo real

        # ---- Detalles (RELACIÓN) ----
        rel = getattr(ticket, "detalles", None) or getattr(ticket, "items", None)
        if rel is not None and hasattr(rel, "all"):
            for d in rel.all():
                # ajusta nombres según tu detalle real
                desc = (
                    getattr(d, "descripcion", None)
                    or getattr(getattr(d, "producto", None), "descripcion", "")
                    or str(getattr(d, "producto", "") or "")
                )
                qty = getattr(d, "cantidad", 1) or 1
                pu  = getattr(d, "precio", None) or getattr(d, "precio_unitario", None) or 0
                detalles.append({"descripcion": desc, "cantidad": qty, "precio": float(pu or 0)})

        # ---- Detalles (JSON fallback) ----
        if not detalles:
            dj = getattr(ticket, "detalles_json", None) or getattr(ticket, "detalles", None)
            if isinstance(dj, str) and dj.strip():
                try:
                    detalles = json.loads(dj)
                except Exception:
                    detalles = []

        # ---- Receta (JSON si existe) ----
        # =========================
        # ✅ RECETA / MEDIDAS
        # =========================
        receta_data = {}

        medida_id = request.GET.get("medida_id")

        mv = None

        # 1️⃣ Si viene medida_id en la URL → usar esa
        if medida_id:
            try:
                mv = MedidaVista.objects.get(pk=int(medida_id))
            except Exception:
                mv = None

        # 2️⃣ Si no viene medida_id → buscar la última del cliente
        if mv is None and cli is not None:
            mv = (
                MedidaVista.objects
                .filter(cliente=cli)
                .order_by(F("fecha_registro").desc(nulls_last=True), "-id")
                .first()
            )

        # 3️⃣ Si encontramos medida → armar diccionario
        if mv:
            receta_data = {
                # LEJOS OD
                "esf_lejos_OD": str(mv.esf_lejos_OD or ""),
                "cil_lejos_OD": str(mv.cil_lejos_OD or ""),
                "eje_lejos_OD": str(mv.eje_lejos_OD or ""),
                "DIP_lejos_OD": str(mv.DIP_lejos_OD or ""),
                "Add_lejos_OD": str(mv.Add_lejos_OD or ""),
                "AV_lejos_OD":  str(mv.AV_lejos_OD or ""),

                # LEJOS OI
                "esf_lejos_OI": str(mv.esf_lejos_OI or ""),
                "cil_lejos_OI": str(mv.cil_lejos_OI or ""),
                "eje_lejos_OI": str(mv.eje_lejos_OI or ""),
                "DIP_lejos_OI": str(mv.DIP_lejos_OI or ""),
                "Add_lejos_OI": str(mv.Add_lejos_OI or ""),
                "AV_lejos_OI":  str(mv.AV_lejos_OI or ""),

                # CERCA OD
                "esf_cerca_OD": str(mv.esf_cerca_OD or ""),
                "cil_cerca_OD": str(mv.cil_cerca_OD or ""),
                "eje_cerca_OD": str(mv.eje_cerca_OD or ""),
                "DIP_cerca_OD": str(mv.DIP_cerca_OD or ""),
                "AV_cerca_OD":  str(mv.AV_cerca_OD or ""),

                # CERCA OI
                "esf_cerca_OI": str(mv.esf_cerca_OI or ""),
                "cil_cerca_OI": str(mv.cil_cerca_OI or ""),
                "eje_cerca_OI": str(mv.eje_cerca_OI or ""),
                "DIP_cerca_OI": str(mv.DIP_cerca_OI or ""),
                "AV_cerca_OI":  str(mv.AV_cerca_OI or ""),
            }


        # ---- Puntos ----
        try:
            puntos_int = int(float(puntos_ic_val)) if puntos_ic_val is not None else 0
        except Exception:
            puntos_int = 0

    else:
        # ===== FALLBACK GET (por si llamas sin BD) =====
        cliente_nombre = request.GET.get("cliente", "Cliente no definido")
        cliente_telefono = request.GET.get("telefono", "")
        vendedor = request.GET.get("vendedor", "")

        fecha_sistema = request.GET.get("fecha_sistema", timezone.now().strftime("%d/%m/%Y"))
        hora_sistema  = request.GET.get("hora_sistema", timezone.now().strftime("%H:%M"))

        fecha_entrega = request.GET.get("fecha_entrega", timezone.now().strftime("%d/%m/%Y"))
        hora_entrega  = request.GET.get("hora_entrega", "--:--")

        a_cuenta = request.GET.get("a_cuenta", "0.00")
        saldo    = request.GET.get("saldo", "0.00")

        puntos_ic = request.GET.get("puntos_ic", "0.00")
        try:
            puntos_int = int(float(puntos_ic))
        except Exception:
            puntos_int = 0

        detalles_json = request.GET.get("detalles", "[]")
        try:
            detalles = json.loads(detalles_json)
        except Exception:
            detalles = []

        numero = request.GET.get("numero")
        if not numero:
            ultimo_numero = ReciboCorrelativo.objects.values_list("numero_actual", flat=True).first()  # no usar max(numero): los históricos usan 10/11/12xxxxxxxx
            numero = ultimo_numero or 1

        try:
            numero_formateado = f"{int(numero):06d}"
        except Exception:
            numero_formateado = "000001"

        receta_data = {}
        rj = request.GET.get("receta")
        if rj:
            try:
                receta_data = json.loads(rj)
            except Exception:
                receta_data = {}

    # Nombres de productos para OT
    nombres_productos = []
    for item in detalles:
        desc = str(item.get("descripcion", "")).strip()
        if desc:
            nombres_productos.append(desc)

    # =========================================================
    # ✅ DIBUJAR 1 RECIBO EN LA HOJA ACTUAL
    # =========================================================
    def dibujar_recibo(copia_n: int):
        total = 0.0
        y = 257  # mm

        # ====== LOGO ======
        ruta_logo = finders.find("core/img/logo.png")
        if ruta_logo and os.path.exists(ruta_logo):
            logo = ImageReader(ruta_logo)
            ancho_logo_pt = 90
            alto_logo_pt = 35
            x_centro_logo = (PAGE_W - ancho_logo_pt) / 2
            p.drawImage(
                logo, x_centro_logo, y * mm,
                width=ancho_logo_pt, height=alto_logo_pt,
                preserveAspectRatio=True, mask="auto"
            )
            y -= 6
        else:
            p.setFont("Helvetica-Bold", 11)
            p.drawCentredString(CENTER_X, y * mm, "OPTICA IC")
            y -= 8

        # Empresa
        p.setFont("Helvetica", 9.5)
        p.drawCentredString(CENTER_X, y * mm, RUC_EMPRESA); y -= 4
        for ln in wrap_text(DIR_EMPRESA, 32):
            p.drawCentredString(CENTER_X, y * mm, ln); y -= 4
        for ln in wrap_text(TELS_EMPRESA, 32):
            p.drawCentredString(CENTER_X, y * mm, ln); y -= 8

        # Ticket
        p.setFont("Helvetica-Bold", 11)
        p.drawCentredString(CENTER_X, y * mm, f"Recibo N\u00B0 {numero_formateado}")
        y -= 12

        # Datos cliente
        p.setFont("Helvetica", 9.5)
        p.drawString(LEFT_X, y * mm, f"Cliente: {cliente_nombre}"); y -= 5
        p.drawString(LEFT_X, y * mm, f"Teléfono: {cliente_telefono}"); y -= 5
        p.drawString(LEFT_X, y * mm, f"Vendedor: {vendedor}"); y -= 5
        p.drawString(LEFT_X, y * mm, f"Emisión: {fecha_sistema} {hora_sistema}"); y -= 5
        p.drawString(LEFT_X, y * mm, f"Entrega: {fecha_entrega} {hora_entrega}"); y -= 6

        hr(y); y -= 6

        # Encabezado productos
        p.setFont("Helvetica-Bold", 9.5)
        p.drawString(COL_QTY_X, y * mm, "Cant.")
        p.drawString(COL_DESC_X, y * mm, "Producto")
        p.drawRightString(COL_SUBTOTAL_X, y * mm, "Subtotal")
        y -= 5
        p.setFont("Helvetica", 9.5)

        # Productos
        for item in detalles:
            qty = float(item.get("cantidad", 1) or 1)
            descripcion = str(item.get("descripcion", "") or "")
            precio_unit = float(item.get("precio", 0) or 0)

            subtotal = qty * precio_unit
            total += subtotal

            lineas_desc = textwrap.wrap(descripcion, 24) or [""]

            p.drawString(COL_QTY_X, y * mm, str(int(qty)) if qty.is_integer() else str(qty))
            p.drawRightString(COL_SUBTOTAL_X, y * mm, f"{subtotal:.2f}")
            p.drawString(COL_DESC_X, y * mm, lineas_desc[0])
            y -= 5

            for desc_line in lineas_desc[1:]:
                p.drawString(COL_DESC_X, y * mm, desc_line)
                y -= 5

            if y < 25:
                hr(y); y -= 6
                return

        # Totales
        hr(y); y -= 6
        p.setFont("Helvetica-Bold", 10)
        p.drawRightString(COL_SUBTOTAL_X, y * mm, f"Total: S/ {total:.2f}"); y -= 5
        p.drawRightString(COL_SUBTOTAL_X, y * mm, f"A cuenta: S/ {a_cuenta}"); y -= 5
        p.drawRightString(COL_SUBTOTAL_X, y * mm, f"Saldo: S/ {saldo}"); y -= 8

        # Despedida
        p.setFont("Helvetica-Bold", 10)
        p.drawCentredString(CENTER_X, y * mm, "¡Gracias por su preferencia!")
        y -= 6

        msg = f"Ud ha ganado {puntos_int} puntos IC que podrá canjear en su próxima compra"
        p.setFont("Helvetica", 9.5)
        for ln in wrap_text(msg, 34):
            p.drawCentredString(CENTER_X, y * mm, ln)
            y -= 5

        y -= 2
        hr(y); y -= 6

    # =========================================================
    # ✅ 1) IMPRIMIR RECIBO 3 VECES (3 hojas)
    # =========================================================
    for copia in (1, 2, 3):
        dibujar_recibo(copia)
        p.showPage()

    # =========================================================
    # ✅ 2) IMPRIMIR OT 1 VEZ
    #    (tu función debe existir y NO hacer showPage() al inicio)
    # =========================================================
    dibujar_orden_trabajo(
        p,
        ancho_mm=WIDTH_MM,
        alto_mm=HEIGHT_MM,
        numero=numero_formateado,
        productos=nombres_productos,
        fecha_emision=fecha_sistema,
        hora_emision=hora_sistema,
        fecha_entrega=fecha_entrega,
        hora_entrega=hora_entrega,
        telefono=cliente_telefono,
        cliente=cliente_nombre,
        vendedor=vendedor,
        receta=receta_data,
    )
    p.showPage()

    p.save()
    pdf_value = buffer.getvalue()
    buffer.close()

    response = HttpResponse(pdf_value, content_type="application/pdf")
    response["Content-Disposition"] = 'inline; filename="ticket.pdf"'
    return response

@role_required("ADMIN", "SUPERVISOR")
@role_required("ADMIN", "SUPERVISOR", "CAJA","VENDEDOR")
def kardex_resumen(request):
    from django.db.models import OuterRef, Subquery

    # Último costo promedio del kardex de cada producto en UNA sola consulta
    # (antes se hacía una consulta por producto: más de 2 mil consultas).
    ultimo_costo = (KardexMovimiento.objects
                    .filter(producto=OuterRef("pk"))
                    .order_by("-fecha", "-id")
                    .values("costo_promedio")[:1])
    productos = (Producto.objects.filter(activo=True)
                 .annotate(ultimo_costo=Subquery(ultimo_costo))
                 .order_by("descripcion"))

    q = (request.GET.get("q") or "").strip()
    if q:
        productos = productos.filter(Q(descripcion__icontains=q) | Q(cod__icontains=q))

    data = []
    for p in productos:
        stock = p.stock or 0
        # ✅ toma el último costo_promedio del kardex; si no existe, usa precio_compra del producto
        costo_prom = p.ultimo_costo if p.ultimo_costo is not None else (p.precio_compra or Decimal("0"))
        valor = Decimal(stock) * Decimal(costo_prom)
        data.append({
            "producto": p,
            "stock": stock,
            "costo_prom": costo_prom,
            "valor": valor,
        })

    # El total se calcula sobre todos los productos; la tabla se muestra por páginas.
    total_valor = sum((x["valor"] for x in data), Decimal("0"))

    from core.paginacion import paginar
    pagina, filtros = paginar(request, data, 100)

    return render(request, "core/kardex_resumen.html", {
        "data": pagina,
        "pagina": pagina,
        "filtros": filtros,
        "q": q,
        "total_valor": total_valor,
    })

@role_required("ADMIN", "SUPERVISOR", "CAJA","VENDEDOR")
def kardex_detalle(request, producto_id):
    """
    GET /kardex/<producto_id>/
    Movimientos del producto en Kardex
    """
    producto = get_object_or_404(Producto, pk=producto_id)

    # Ajusta si tu modelo tiene otro nombre o app
    movimientos = KardexMovimiento.objects.filter(producto=producto).order_by("fecha", "id")

    return render(request, "core/kardex_detalle.html", {
        "producto": producto,
        "movimientos": movimientos,
    })


from .caja import get_or_create_caja

@role_required("ADMIN", "SUPERVISOR", "CAJA")
def caja_cobrar_saldo(request, fecha, ticket_id):
    fecha_dt = datetime.strptime(fecha, "%Y-%m-%d").date()
    caja = get_or_create_caja(fecha_dt)
    ticket = get_object_or_404(TicketVenta, pk=ticket_id)

    if request.method == "POST":
        if caja.cerrada:
            messages.error(request, "La caja está cerrada.")
            return redirect("caja_detalle", fecha=fecha)

        monto = Decimal(request.POST.get("monto") or "0")
        medio = request.POST.get("medio_pago") or "EFECTIVO"

        if monto <= 0:
            messages.error(request, "Monto inválido.")
            return redirect("caja_detalle", fecha=fecha)

        MovimientoCaja.objects.create(
            caja=caja,
            tipo="IN",
            medio_pago=medio,
            categoria="VENTA" if ticket.fecha_emision == fecha_dt else "COBRANZA",
            descripcion=f"Cobro saldo ticket #{ticket.numero}",
            monto=monto,
            ticket=ticket,
            fuente="MANUAL",
        )

        return redirect("caja_detalle", fecha=fecha)

    return redirect("caja_detalle", fecha=fecha)

from .caja import importar_cobros_a_caja

@role_required("ADMIN", "SUPERVISOR", "CAJA")
def caja_importar_ventas(request, fecha):
    fecha_dt = datetime.strptime(fecha, "%Y-%m-%d").date()
    importar_cobros_a_caja(fecha_dt)
    return redirect("caja_detalle", fecha=fecha)

@role_required("ADMIN", "SUPERVISOR", "CAJA")
def caja_hoy(request):
    """
    Redirige a la caja del día actual
    """
    hoy = timezone.localdate()
    return redirect("caja_detalle", fecha=hoy.strftime("%Y-%m-%d"))

@role_required("ADMIN", "SUPERVISOR", "CAJA")
def caja_detalle(request, fecha):
    """
    Muestra la caja de una fecha específica
    """
    fecha_dt = datetime.strptime(fecha, "%Y-%m-%d").date()

    # obtiene o crea la caja del día
    caja = get_or_create_caja(fecha_dt)

    # movimientos del día
    movimientos = caja.movimientos.all().order_by("-fecha_hora")

    def neto_por_medio(medio):
        ing = caja.movimientos.filter(tipo="IN", medio_pago=medio).aggregate(s=Sum("monto"))["s"] or Decimal("0.00")
        eg  = caja.movimientos.filter(tipo="OUT", medio_pago=medio).aggregate(s=Sum("monto"))["s"] or Decimal("0.00")
        return ing - eg

    esperado_efectivo = neto_por_medio("EFECTIVO") + Decimal(caja.saldo_inicial or 0)  # saldo inicial se asume efectivo
    esperado_yape = neto_por_medio("YAPE")
    esperado_tarjeta = neto_por_medio("TARJETA")
    esperado_transferencia = neto_por_medio("TRANSFERENCIA")




    return render(request, "core/caja_detalle.html", {
        "caja": caja,
        "movs": movimientos,
        "esperado_efectivo": esperado_efectivo,
        "esperado_yape": esperado_yape,
        "esperado_tarjeta": esperado_tarjeta,
        "esperado_transferencia": esperado_transferencia,
    })


@role_required("ADMIN", "SUPERVISOR", "CAJA")
def caja_agregar_movimiento(request, fecha):
    """
    Movimiento manual (ingreso / egreso)
    """
    fecha_dt = datetime.strptime(fecha, "%Y-%m-%d").date()
    caja = get_or_create_caja(fecha_dt)

    if request.method == "POST":
        if caja.cerrada:
            return redirect("caja_detalle", fecha=fecha)

        tipo = request.POST.get("tipo")
        medio = request.POST.get("medio_pago")
        categoria = request.POST.get("categoria")
        descripcion = request.POST.get("descripcion", "")
        monto = Decimal(request.POST.get("monto") or "0")

        if monto > 0:
            MovimientoCaja.objects.create(
                caja=caja,
                tipo=tipo,
                medio_pago=medio,
                categoria=categoria,
                descripcion=descripcion,
                monto=monto,
                fuente="MANUAL",
            )

    return redirect("caja_detalle", fecha=fecha)

@role_required("ADMIN", "SUPERVISOR", "CAJA", "VENDEDOR")
def registrar_pago_ticket(request, ticket_id):

    ticket = get_object_or_404(
        TicketVenta,
        pk=ticket_id
    )

    if request.method != "POST":
        return redirect("saldos_pendientes")

    medio_pago = (
        request.POST.get("medio_pago")
        or ""
    ).strip().upper()

    monto = Decimal(
        request.POST.get("monto")
        or "0"
    )

    medios_validos = {
        "EFECTIVO",
        "YAPE",
        "TARJETA",
        "TRANSFERENCIA",
    }

    # ========================================================
    # 1. VALIDACIONES
    # ========================================================

    if medio_pago not in medios_validos:

        messages.error(
            request,
            "Medio de pago inválido."
        )

        return redirect(
            "saldos_pendientes"
        )

    if monto <= 0:

        messages.error(
            request,
            "El monto debe ser mayor a 0."
        )

        return redirect(
            "saldos_pendientes"
        )

    saldo_actual = Decimal(
        ticket.saldo or 0
    )

    if monto > saldo_actual:

        messages.error(
            request,
            (
                "El monto no puede ser mayor "
                f"al saldo (S/ {saldo_actual})."
            )
        )

        return redirect(
            "saldos_pendientes"
        )

    # ========================================================
    # 2. REGISTRAR PAGO Y ACTUALIZAR TICKET
    # ========================================================

    with transaction.atomic():

        # ----------------------------------------------------
        # CREAR PAGO
        # ----------------------------------------------------

        pago = PagoTicket.objects.create(
            ticket=ticket,
            medio_pago=medio_pago,
            monto=monto,
        )

        # ----------------------------------------------------
        # RECALCULAR TOTAL PAGADO
        # ----------------------------------------------------

        total_pagado = (
            ticket.pagos
            .aggregate(
                s=Sum("monto")
            )["s"]
            or Decimal("0.00")
        )

        ticket.a_cuenta = total_pagado

        ticket.saldo = (
            Decimal(ticket.total or 0)
            - total_pagado
        )

        if ticket.saldo < 0:
            ticket.saldo = Decimal("0.00")

        ticket.save(
            update_fields=[
                "a_cuenta",
                "saldo",
            ]
        )

        # ====================================================
        # 3. CONTABILIZAR DESPUÉS DEL COMMIT
        # ====================================================
        #
        # El pago comercial queda guardado primero.
        # Si Contabilidad falla, no perdemos el cobro.
        # ====================================================

        ticket_id_contable = ticket.id
        pago_id_contable = pago.id

        def contabilizar_pago_despues():

            try:

                ticket_contable = (
                    TicketVenta.objects.get(
                        id=ticket_id_contable
                    )
                )

                resultado = (
                    contabilizar_cobros_ticket(
                        ticket_contable
                    )
                )

                print(
                    "===================================="
                )

                print(
                    "CONTABILIDAD COBRO "
                    f"TICKET {ticket_contable.numero}"
                )

                print(
                    "PagoTicket:",
                    pago_id_contable
                )

                print(
                    "Asientos nuevos:",
                    len(
                        resultado[
                            "asientos_creados"
                        ]
                    )
                )

                print(
                    "Pagos omitidos:",
                    resultado[
                        "pagos_omitidos"
                    ]
                )

                print(
                    "===================================="
                )

            except Exception as e:

                print(
                    "===================================="
                )

                print(
                    "ERROR CONTABILIZANDO "
                    "PAGO DEL TICKET",
                    ticket_id_contable,
                    ":",
                    e
                )

                print(
                    "El PagoTicket quedó registrado. "
                    "La contabilización puede "
                    "realizarse posteriormente."
                )

                print(
                    "===================================="
                )

        transaction.on_commit(
            contabilizar_pago_despues
        )

    # ========================================================
    # 4. MENSAJE
    # ========================================================

    messages.success(
        request,
        (
            f"Pago registrado para "
            f"Ticket #{ticket.numero}."
        )
    )

    return redirect(
        "saldos_pendientes"
    )

@role_required("ADMIN", "SUPERVISOR", "CAJA" ,"VENDEDOR")
def saldos_pendientes(request):
    q = (request.GET.get("q") or "").strip()

    tickets = TicketVenta.objects.filter(saldo__gt=0).select_related("cliente").order_by("-fecha_emision", "-numero")

    if q:
        # Busca por número de ticket o nombre de cliente
        tickets = tickets.filter(
            Q(numero__icontains=q) |
            Q(cliente__nombre__icontains=q)
        )

    return render(request, "core/saldos_pendientes.html", {
        "tickets": tickets,
        "q": q
    })

@role_required("ADMIN", "SUPERVISOR", "CAJA")
def caja_cerrar(request, fecha):
    fecha_dt = datetime.strptime(fecha, "%Y-%m-%d").date()
    caja = get_or_create_caja(fecha_dt)

    if request.method != "POST":
        return redirect("caja_detalle", fecha=fecha)

    if caja.cerrada:
        return redirect("caja_detalle", fecha=fecha)

    def neto_por_medio(medio):
        ing = caja.movimientos.filter(tipo="IN", medio_pago=medio).aggregate(s=Sum("monto"))["s"] or Decimal("0.00")
        eg = caja.movimientos.filter(tipo="OUT", medio_pago=medio).aggregate(s=Sum("monto"))["s"] or Decimal("0.00")
        return ing - eg

    esperado_ef = neto_por_medio("EFECTIVO") + Decimal(caja.saldo_inicial or 0)
    esperado_ya = neto_por_medio("YAPE")
    esperado_ta = neto_por_medio("TARJETA")
    esperado_tr = neto_por_medio("TRANSFERENCIA")

    arqueo_ef = Decimal(request.POST.get("arqueo_efectivo") or "0")
    arqueo_ya = Decimal(request.POST.get("arqueo_yape") or "0")
    arqueo_ta = Decimal(request.POST.get("arqueo_tarjeta") or "0")
    arqueo_tr = Decimal(request.POST.get("arqueo_transferencia") or "0")

    caja.arqueo_efectivo = arqueo_ef
    caja.arqueo_yape = arqueo_ya
    caja.arqueo_tarjeta = arqueo_ta
    caja.arqueo_transferencia = arqueo_tr

    caja.dif_efectivo = arqueo_ef - esperado_ef
    caja.dif_yape = arqueo_ya - esperado_ya
    caja.dif_tarjeta = arqueo_ta - esperado_ta
    caja.dif_transferencia = arqueo_tr - esperado_tr

    caja.observacion = request.POST.get("observacion", "")

    caja.cerrada = True
    caja.fecha_cierre = timezone.now()
    caja.save()

    messages.success(request, "Caja cerrada con arqueo.")
    return redirect("caja_detalle", fecha=fecha)


def _es_admin(user):
    return user.is_authenticated and (user.is_superuser or user.is_staff)


# reabrir caja
@role_required("ADMIN")
@user_passes_test(_es_admin)
def caja_reabrir(request, fecha):
    fecha_dt = datetime.strptime(fecha, "%Y-%m-%d").date()
    caja = get_or_create_caja(fecha_dt)

    if request.method != "POST":
        return redirect("caja_detalle", fecha=fecha)

    # Reabrir
    caja.cerrada = False
    caja.fecha_cierre = None

    # Opcional: limpiar arqueo/diferencias al reabrir (recomendado)
    caja.arqueo_efectivo = None
    caja.arqueo_yape = None
    caja.arqueo_tarjeta = None
    caja.arqueo_transferencia = None

    caja.dif_efectivo = None
    caja.dif_yape = None
    caja.dif_tarjeta = None
    caja.dif_transferencia = None

    caja.save()
    messages.success(request, "Caja reabierta (solo admin).")
    return redirect("caja_detalle", fecha=fecha)

@login_required
@role_required("ADMIN", "SUPERVISOR", "CAJA")
def caja_reporte_pdf(request, fecha):
    fecha_dt = datetime.strptime(fecha, "%Y-%m-%d").date()
    caja = get_or_create_caja(fecha_dt)

    movs = caja.movimientos.all().order_by("fecha_hora")

    # Totales esperados por medio (los mismos que usas en caja_detalle)
    def neto_por_medio(medio):
        ing = caja.movimientos.filter(tipo="IN", medio_pago=medio).aggregate(s=Sum("monto"))["s"] or Decimal("0.00")
        eg  = caja.movimientos.filter(tipo="OUT", medio_pago=medio).aggregate(s=Sum("monto"))["s"] or Decimal("0.00")
        return ing - eg

    esperado_efectivo = neto_por_medio("EFECTIVO") + Decimal(caja.saldo_inicial or 0)  # saldo inicial efectivo
    esperado_yape = neto_por_medio("YAPE")
    esperado_tarjeta = neto_por_medio("TARJETA")
    esperado_transferencia = neto_por_medio("TRANSFERENCIA")

    context = {
        "caja": caja,
        "movs": movs,
        "esperado_efectivo": esperado_efectivo,
        "esperado_yape": esperado_yape,
        "esperado_tarjeta": esperado_tarjeta,
        "esperado_transferencia": esperado_transferencia,
    }

    pdf_bytes = render_to_pdf("core/caja_cierre_ticket80.html", context)
    if not pdf_bytes:
        return HttpResponse("Error generando PDF", status=500)

    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="cierre_caja_{fecha}.pdf"'
    return response


# Pantalla TV
@role_required("ADMIN", "SUPERVISOR", "CAJA","VENDEDOR","TALLER")
def tv_ordenes(request):
    try:
        from incentivos.params import P
        repetir = P("WA_ESPERA_REPETIR_MIN")
    except Exception:
        repetir = 10
    return render(request, "core/tv_ordenes.html", {"wa_repetir_min": repetir})

@role_required("ADMIN", "SUPERVISOR", "CAJA","VENDEDOR","TALLER")
def tv_ordenes_data(request):
    hoy = timezone.localdate()

    qs = (
        OrdenTrabajo.objects
        .select_related("ticket", "ticket__cliente")
        .order_by("-ticket__numero")
        .filter(
            Q(estado__in=["LAB_PEDIDO","LAB_EN_PROCESO","BISELADO","UV","LISTO"]) |
            Q(estado="ENTREGADO", ts_entregado__date=hoy)
        )
    )

    data = []

    for ot in qs:
        t = ot.ticket

        # Cliente público: Inicial + Apellido
        inicial = ""
        apellido = ""
        if t.cliente_id and getattr(t.cliente, "nombre", None):
            parts = t.cliente.nombre.strip().split()
            if len(parts) >= 1:
                inicial = parts[0][0].upper()
            if len(parts) >= 2:
                apellido = parts[-1].upper()

        cliente_publico = f"{inicial}. {apellido}".strip() if (inicial or apellido) else "CLIENTE"

        due_dt = ot.due_datetime()
        now = timezone.now()

        # ✅ Vencido respecto al tiempo actual (solo para estado no ENTREGADO)
        vencido = bool(due_dt and now > due_dt and ot.estado != "ENTREGADO")

        # ✅ Minutos de atraso: usa el método que congela en LISTO
        min_atraso = ot.minutos_retraso()


        if ot.estado == "ENTREGADO":
            semaforo = "green" if ot.a_tiempo() else "red"
        else:
            if due_dt:
                mins_para_entrega = int((due_dt - now).total_seconds() // 60)
                if mins_para_entrega <= 0:
                    semaforo = "red"
                elif mins_para_entrega <= 30:
                    semaforo = "yellow"
                else:
                    semaforo = "green"
            else:
                semaforo = "green"

        data.append({
            "ticket": t.numero,
            "cliente": cliente_publico,
            "estado": ot.estado_publico(),
            "estado_code": ot.estado,
            "due_str": due_dt.strftime("%d/%m %H:%M") if due_dt else "",
            "vencido": vencido and ot.estado != "ENTREGADO",
            "min_atraso": min_atraso,
            "a_tiempo": (min_atraso == 0),
            "ts_listo": ot.ts_listo.isoformat() if ot.ts_listo else None,
            "semaforo": semaforo,
        })

    entregados_hoy = OrdenTrabajo.objects.filter(
        estado="ENTREGADO",
        ts_entregado__date=hoy
    )

    total_hoy = entregados_hoy.count()
    ontime_hoy = sum(1 for ot in entregados_hoy if ot.a_tiempo())

    # Clientes de WhatsApp esperando respuesta (lo calcula Puntos IC)
    try:
        from incentivos.services import clientes_esperando
        whatsapp = clientes_esperando()
    except Exception:
        whatsapp = {"cantidad": 0, "minutos": 0}

    return JsonResponse({
        "items": data,
        "kpi": {
            "entregados_hoy": total_hoy,
            "a_tiempo_hoy": ontime_hoy,
        },
        "whatsapp": whatsapp,
    })



from django.contrib.auth.decorators import login_required

@login_required
@role_required("ADMIN", "SUPERVISOR", "CAJA","VENDEDOR","TALLER")
def actualizar_estado_orden(request, ticket_id):
    if request.method != "POST":
        return JsonResponse({"ok": False, "error": "POST requerido"}, status=400)

    ot = OrdenTrabajo.objects.select_related("ticket", "ticket__cliente").get(ticket__id=ticket_id)
    nuevo = (request.POST.get("estado") or "").strip()

    estado_anterior = ot.estado

    validos = {k for k, _ in OrdenTrabajo.ESTADOS}
    if nuevo not in validos:
        return JsonResponse({"ok": False, "error": "Estado inválido"}, status=400)

    ot.estado = nuevo

    now = timezone.now()

    if nuevo == "LAB_PEDIDO":
        ot.ts_lab_pedido = ot.ts_lab_pedido or now
    if nuevo == "BISELADO":
        ot.ts_biselado = ot.ts_biselado or now
    if nuevo == "UV":
        ot.ts_uv = ot.ts_uv or now
    if nuevo == "LISTO":
        ot.ts_listo = ot.ts_listo or now
    if nuevo == "ENTREGADO":
        ot.ts_entregado = ot.ts_entregado or now

    ot.save()

    #Avisar lentes listos

    if estado_anterior != "LISTO" and ot.estado == "LISTO":
        try:
            enviar_aviso_lentes_listos(ot)
        except Exception as e:
            print("ERROR ENVIANDO WHATSAPP LISTO:", e)

    return JsonResponse({"ok": True})
    
@login_required
@role_required("ADMIN", "SUPERVISOR", "TALLER", "CAJA","VENDEDOR")
def operador_ordenes(request):
    q = (request.GET.get("q") or "").strip()

    # Activas: todo menos ENTREGADO (o entregados de hoy si quieres verlos)
    qs = OrdenTrabajo.objects.select_related("ticket", "ticket__cliente").order_by("ticket")

    qs = qs.filter(estado__in=["LAB_PEDIDO","LAB_EN_PROCESO","BISELADO","UV","LISTO"])

    if q:
        qs = qs.filter(
            Q(ticket__numero__icontains=q) |
            Q(ticket__cliente__nombre__icontains=q)
        )

    return render(request, "core/operador_ordenes.html", {
        "ordenes": qs,
        "q": q,
        # Semáforo (minutos): ajusta libremente
        "SLA_OK": 0,
        "SLA_AMARILLO": 10,  # 1..10 min tarde = amarillo
        "SLA_ROJO": 11,      # >=11 min tarde = rojo
    })

@login_required
@role_required("ADMIN", "SUPERVISOR", "CAJA", "VENDEDOR", "TALLER")
def operador_cambiar_estado(request, ticket_id):
    if request.method != "POST":
        return redirect("operador_ordenes")

    ot = get_object_or_404(OrdenTrabajo, ticket__id=ticket_id)
    nuevo = (request.POST.get("estado") or "").strip()

    estado_anterior = ot.estado

    validos = {k for k, _ in OrdenTrabajo.ESTADOS}
    if nuevo not in validos:
        return redirect("operador_ordenes")

    now = timezone.now()
    ot.estado = nuevo

    if nuevo == "LAB_PEDIDO":
        ot.ts_lab_pedido = ot.ts_lab_pedido or now
    elif nuevo == "LAB_EN_PROCESO":
        ot.ts_lab_pedido = ot.ts_lab_pedido or now
    elif nuevo == "BISELADO":
        ot.ts_biselado = ot.ts_biselado or now
    elif nuevo == "UV":
        ot.ts_uv = ot.ts_uv or now
    elif nuevo == "LISTO":
        ot.ts_listo = ot.ts_listo or now
    elif nuevo == "ENTREGADO":
        ot.ts_entregado = ot.ts_entregado or now

    ot.save()

    #Aviso lentes listos
    if estado_anterior != "LISTO" and ot.estado == "LISTO":
        try:
            enviar_aviso_lentes_listos(ot)
        except Exception as e:
            print("ERROR ENVIANDO WHATSAPP LISTO:", e)

    return redirect("operador_ordenes")

@role_required("ADMIN", "SUPERVISOR", "CAJA", "VENDEDOR")
def lista_ventas(request):

    recibo = request.GET.get("recibo", "").strip()
    nombre = request.GET.get("nombre", "").strip()
    fecha = request.GET.get("fecha", "").strip()

    ventas = (
        DetalleTicketVenta.objects
        .select_related("ticket_numero", "ticket_numero__cliente")
        .annotate(
            monto=ExpressionWrapper(
                F("cantidad") * F("precio"),
                output_field=DecimalField(max_digits=10, decimal_places=2)
            )
        )
        .order_by("-ticket_numero__fecha_emision", "-id")
    )

    if recibo:
        ventas = ventas.filter(ticket_numero__numero__icontains=recibo)

    if nombre:
        ventas = ventas.filter(
            Q(ticket_numero__cliente__nombre__icontains=nombre) |
            Q(descripcion__icontains=nombre)
        )

    if fecha:
        ventas = ventas.filter(ticket_numero__fecha_emision=fecha)

    # Paginación: con el historial importado hay decenas de miles de líneas.
    from django.core.paginator import Paginator
    pagina = Paginator(ventas, 200).get_page(request.GET.get("page"))
    filtros = request.GET.copy()
    filtros.pop("page", None)

    return render(request, "core/lista_ventas.html", {
        "ventas": pagina,
        "pagina": pagina,
        "filtros": filtros.urlencode(),
    })

# ============================================================
# VENTAS: EDITAR / ELIMINAR CON CONTROL CONTABLE
# ============================================================

def _motivos_bloqueo_venta(ticket):
    """
    Razones por las que una venta ya no puede modificarse ni
    eliminarse directamente (lista vacía = se puede).
    Si ya tiene efectos contables, debe anularse con una
    nota de crédito.
    """

    from contabilidad.models import (
        AsientoContable,
        CompraDirectaVenta,
        NotaCredito,
        PropuestaCostoVenta,
    )

    motivos = []

    pagos_ids = list(ticket.pagos.values_list("id", flat=True))

    asientos = (
        AsientoContable.objects
        .exclude(estado=AsientoContable.Estado.ANULADO)
        .filter(
            Q(origen__in=["VENTA", "COSTO_VENTA"], origen_id=ticket.id)
            | Q(origen="COBRO_TICKET", origen_id__in=pagos_ids)
        )
    )

    if asientos.exists():
        motivos.append("ya tiene asientos contables (venta, costo o cobro)")

    if NotaCredito.objects.filter(ticket=ticket).exists():
        motivos.append("tiene notas de crédito")

    propuesta = PropuestaCostoVenta.objects.filter(ticket=ticket).first()

    if propuesta:

        if propuesta.estado == PropuestaCostoVenta.Estado.CONTABILIZADA:
            motivos.append("su costo de venta ya está contabilizado")

        if CompraDirectaVenta.objects.filter(
            detalle_costo__propuesta=propuesta,
        ).filter(
            Q(estado=CompraDirectaVenta.Estado.CONTABILIZADA)
            | Q(pagos_proveedor__isnull=False)
        ).exists():
            motivos.append("tiene compras a proveedores contabilizadas o pagadas")

    if MovimientoCaja.objects.filter(ticket=ticket, caja__cerrada=True).exists():
        motivos.append("sus cobros están en una caja ya cerrada")

    return motivos


def _mensaje_bloqueo(ticket, motivos, accion):
    return (
        f"No se puede {accion} del recibo {ticket.numero:06d} porque "
        + "; ".join(motivos)
        + ". Puedes corregir la descripción con «Editar». Si el error está "
        "en cantidades o precios, usa «Eliminar recibo» para anular la venta "
        "y registrarla de nuevo (si el mes ya cerró, corresponde una nota de crédito)."
    )


def _borrar_costo_pendiente_detalle(detalle):
    """
    Si el producto tiene un costo de venta pendiente (sin
    contabilizar), lo elimina junto con su compra directa.
    """

    from contabilidad.models import CompraDirectaVenta, DetallePropuestaCostoVenta

    costo = DetallePropuestaCostoVenta.objects.filter(detalle_ticket=detalle).first()

    if costo:
        CompraDirectaVenta.objects.filter(detalle_costo=costo).delete()
        costo.delete()


def _actualizar_totales_ticket(ticket, diferencia):
    """
    Ajusta el total del recibo en `diferencia` (negativa si baja)
    y recalcula el saldo con lo ya pagado. Se ajusta por diferencia
    para respetar descuentos aplicados al registrar la venta.
    """

    ticket.total = Decimal(ticket.total or 0) + diferencia

    pagado = ticket.pagos.aggregate(s=Sum("monto"))["s"] or Decimal("0.00")

    ticket.a_cuenta = pagado
    ticket.saldo = max(ticket.total - pagado, Decimal("0.00"))

    ticket.save(update_fields=["total", "a_cuenta", "saldo"])


def _importe_detalle(detalle):
    return Decimal(detalle.cantidad or 0) * Decimal(detalle.precio or 0)


@require_http_methods(["GET", "POST"])
@role_required("ADMIN", "SUPERVISOR")
def editar_venta(request, pk):
    detalle = get_object_or_404(
        DetalleTicketVenta.objects.select_related("ticket_numero", "producto"),
        pk=pk,
    )
    ticket = detalle.ticket_numero

    motivos = _motivos_bloqueo_venta(ticket)

    # --------------------------------------------------------
    # Venta ya contabilizada: solo se corrige el texto, que no
    # afecta ningún importe ni asiento.
    # --------------------------------------------------------

    if motivos:

        if request.method == "POST":
            form = DescripcionVentaForm(request.POST, instance=detalle)
            if form.is_valid():
                form.save()
                messages.success(request, "Descripción corregida.")
                return redirect("lista_ventas")
        else:
            form = DescripcionVentaForm(instance=detalle)

        return render(request, "core/editar_venta.html", {
            "form": form,
            "detalle": detalle,
            "solo_descripcion": True,
        })

    importe_anterior = _importe_detalle(detalle)
    producto_anterior = detalle.producto

    if request.method == "POST":
        form = DetalleTicketVentaForm(request.POST, instance=detalle)
        if form.is_valid():
            detalle_nuevo = form.save(commit=False)
            diferencia = _importe_detalle(detalle_nuevo) - importe_anterior

            pagado = ticket.pagos.aggregate(s=Sum("monto"))["s"] or Decimal("0.00")

            if Decimal(ticket.total or 0) + diferencia < pagado:
                messages.error(
                    request,
                    "Con este cambio el total quedaría por debajo de lo que el "
                    f"cliente ya pagó (S/ {pagado:.2f}). Corrige primero los pagos.",
                )
            else:
                with transaction.atomic():
                    # El costo pendiente quedó desactualizado: se recalcula
                    # cuando se valide el costo de venta del recibo.
                    _borrar_costo_pendiente_detalle(detalle)
                    detalle_nuevo.save()

                    if diferencia:
                        _actualizar_totales_ticket(ticket, diferencia)

                    for producto in {producto_anterior, detalle_nuevo.producto}:
                        if producto:
                            recalcular_kardex_producto(producto)

                messages.success(request, "Producto vendido actualizado.")
                return redirect("lista_ventas")
    else:
        form = DetalleTicketVentaForm(instance=detalle)

    return render(request, "core/editar_venta.html", {
        "form": form,
        "detalle": detalle
    })


@require_http_methods(["POST"])
@role_required("ADMIN")
def eliminar_venta(request, pk):
    """Elimina un producto de un recibo (no el recibo completo)."""

    detalle = get_object_or_404(
        DetalleTicketVenta.objects.select_related("ticket_numero", "producto"),
        pk=pk,
    )
    ticket = detalle.ticket_numero

    motivos = _motivos_bloqueo_venta(ticket)

    if motivos:
        messages.error(request, _mensaje_bloqueo(ticket, motivos, "eliminar productos"))
        return redirect("lista_ventas")

    if ticket.detalles.count() == 1:
        messages.error(
            request,
            f"Es el único producto del recibo {ticket.numero:06d}. "
            "Para quitarlo, elimina el recibo completo.",
        )
        return redirect("lista_ventas")

    importe = _importe_detalle(detalle)
    pagado = ticket.pagos.aggregate(s=Sum("monto"))["s"] or Decimal("0.00")

    if Decimal(ticket.total or 0) - importe < pagado:
        messages.error(
            request,
            "Sin este producto el total quedaría por debajo de lo que el "
            f"cliente ya pagó (S/ {pagado:.2f}). Corrige primero los pagos.",
        )
        return redirect("lista_ventas")

    producto = detalle.producto

    with transaction.atomic():
        _borrar_costo_pendiente_detalle(detalle)
        detalle.delete()
        _actualizar_totales_ticket(ticket, -importe)

        # Devuelve el producto al stock.
        if producto:
            recalcular_kardex_producto(producto)

    messages.success(
        request,
        f"Producto eliminado del recibo {ticket.numero:06d}. "
        f"Nuevo total: S/ {ticket.total:.2f}.",
    )
    return redirect("lista_ventas")


@require_http_methods(["POST"])
@role_required("ADMIN")
def eliminar_recibo(request, ticket_id):
    """
    Elimina un recibo ingresado por error, solo si todavía no
    tiene efectos contables.
    """

    from contabilidad.models import (
        CompraDirectaVenta,
        PropuestaCostoVenta,
        ServicioTerceroVenta,
    )

    ticket = get_object_or_404(TicketVenta, pk=ticket_id)

    motivos = _motivos_bloqueo_venta(ticket)

    if motivos:
        # Ya está contabilizada: no se borra, se anula.
        messages.info(
            request,
            f"El recibo {ticket.numero:06d} ya está contabilizado, así que no "
            "se puede borrar directamente. Revisa aquí si puede anularse.",
        )
        return redirect("anular_venta", ticket_id=ticket.id)

    productos = {
        detalle.producto
        for detalle in ticket.detalles.select_related("producto")
        if detalle.producto_id
    }

    numero = ticket.numero

    with transaction.atomic():

        # Cobros registrados en la caja (abierta) por este recibo.
        MovimientoCaja.objects.filter(ticket=ticket).delete()

        propuesta = PropuestaCostoVenta.objects.filter(ticket=ticket).first()

        if propuesta:
            # Las compras directas protegen al detalle del costo.
            CompraDirectaVenta.objects.filter(detalle_costo__propuesta=propuesta).delete()
            ServicioTerceroVenta.objects.filter(propuesta=propuesta).delete()
            # Borra también sus detalles (CASCADE).
            propuesta.delete()

        # Borra detalles, pagos y orden de trabajo (CASCADE).
        ticket.delete()

        # Devuelve al stock los productos que salieron con esta venta.
        for producto in productos:
            recalcular_kardex_producto(producto)

    messages.success(
        request,
        f"Recibo {numero:06d} eliminado junto con sus productos, pagos "
        "y costo de venta pendiente.",
    )
    return redirect("lista_ventas")


@role_required("ADMIN", "SUPERVISOR", "CAJA")
def eliminar_movimiento(request, id):
    movimiento = get_object_or_404(MovimientoCaja.objects.select_related("caja"), id=id)
    fecha = movimiento.caja.fecha.strftime("%Y-%m-%d")

    if request.method == "POST":

        # Igual que al agregar: una caja cerrada no se modifica.
        # Si hay que corregirla, un ADMIN la reabre primero.
        if movimiento.caja.cerrada:
            messages.error(
                request,
                "La caja de este día está cerrada. Para eliminar un "
                "movimiento, un administrador debe reabrirla primero.",
            )
        elif movimiento.estado_contable == "CONTABILIZADO":
            messages.error(
                request,
                "Este movimiento ya está contabilizado. Anula primero la operación "
                "en Contabilidad y luego elimínalo.",
            )
        else:
            movimiento.delete()
            messages.success(request, "Movimiento eliminado correctamente.")

    # vuelve a la caja de ese día
    return redirect("caja_detalle", fecha=fecha)


@role_required("ADMIN", "SUPERVISOR")
def buscar_producto_codigo(request):
    q = request.GET.get("q", "").strip()

    # El código exacto va primero, así la lectora siempre lo encuentra
    productos = productos_por_codigo(q, limite=10)

    data = [
        {
            "cod": p.cod,
            "descripcion": p.descripcion,
            "precio_compra": float(p.precio_compra or 0),
            "precio_venta": float(p.precio_venta or 0),
            "tipo": p.tipo or "",
        }
        for p in productos
    ]

    return JsonResponse(data, safe=False)


@login_required
@role_required("ADMIN", "SUPERVISOR", "CAJA", "VENDEDOR", "TALLER")
def seguimiento_whatsapp(request):
    """
    Listados de seguimiento por WhatsApp.

    Encuestas: sin cambios.
    Controles de menores, renovación y reactivación: reglas en
    core/seguimiento.py
      - Controles:    una sola fila por menor.
      - Renovación:   última compra entre 12 y menos de 18 meses
                      (por cliente, no exige orden de trabajo).
      - Reactivación: última compra de 18 meses o más.
      - Ninguna de las dos si recibió renovación o reactivación
        en los últimos 12 meses.
    """

    from core.seguimiento import (
        clientes_reactivacion_lista,
        clientes_renovacion_qs,
        controles_menores_qs,
    )

    hoy = timezone.localdate()

    # Encuesta: entre 7 y 30 días desde la entrega
    encuesta_desde = hoy - timedelta(days=30)
    encuesta_hasta = hoy - timedelta(days=7)

    encuestas = OrdenTrabajo.objects.select_related(
        "ticket", "ticket__cliente"
    ).filter(
        estado="ENTREGADO",
        ts_entregado__date__gte=encuesta_desde,
        ts_entregado__date__lte=encuesta_hasta,
        encuesta_enviada=False,
        ticket__cliente__telefono__isnull=False,
    ).exclude(
        ticket__cliente__telefono=""
    ).order_by("-ts_entregado")

    # Control menores: 6 a 9 meses desde la entrega, una fila por menor
    controles_menores = controles_menores_qs(hoy)

    # Renovación: por cliente (incluye compras históricas sin orden)
    renovaciones = list(clientes_renovacion_qs(hoy))

    clientes_reactivacion = clientes_reactivacion_lista(hoy)

    # Paginación: renovaciones y reactivaciones tienen cientos de clientes.
    from core.paginacion import paginar
    pag_renov, filtros_renov = paginar(request, renovaciones, 50, param="p_renov")
    pag_react, filtros_react = paginar(request, clientes_reactivacion, 50, param="p_react")

    return render(request, "core/seguimiento_whatsapp.html", {
        "encuestas": encuestas,
        "controles_menores": controles_menores,
        "renovaciones": pag_renov,
        "pag_renov": pag_renov,
        "filtros_renov": filtros_renov,
        "clientes_reactivacion": pag_react,
        "pag_react": pag_react,
        "filtros_react": filtros_react,
        "solo_lectura_lista": _lista_wa_solo_lectura(request.user),
    })


@login_required
@role_required("ADMIN", "SUPERVISOR", "CAJA", "VENDEDOR", "TALLER")
@lista_wa_asignada
def enviar_encuesta_manual(request, orden_id):
    orden = get_object_or_404(OrdenTrabajo, id=orden_id)

    if request.method == "POST":
        try:
            enviado = enviar_encuesta_7_dias(orden)

            if enviado:
                orden.encuesta_enviada = True
                orden.save(update_fields=["encuesta_enviada"])
                messages.success(request, "Encuesta enviada correctamente.")
            else:
                messages.error(request, "No se pudo enviar la encuesta. Revisa teléfono, plantilla o ventana de WhatsApp.")

        except Exception as e:
            print("ERROR ENVIANDO ENCUESTA:", e)
            messages.error(request, f"Error enviando encuesta: {e}")

    return redirect("seguimiento_whatsapp")


@login_required
@role_required("ADMIN", "SUPERVISOR", "CAJA", "VENDEDOR", "TALLER")
@lista_wa_asignada
def enviar_control_menor_manual(request, orden_id):
    orden = get_object_or_404(OrdenTrabajo, id=orden_id)

    if request.method == "POST":
        try:
            enviado = enviar_control_menor_6_meses(orden)

            # Solo se marca como enviado si Meta aceptó el mensaje
            if enviado:
                orden.control_menor_enviado = True
                orden.fecha_ultimo_control_menor = timezone.localdate()

                orden.save(update_fields=[
                    "control_menor_enviado",
                    "fecha_ultimo_control_menor",
                ])

                messages.success(request, "Control de menor enviado correctamente.")
            else:
                messages.error(
                    request,
                    "No se pudo enviar el control. Revisa el teléfono o la "
                    "plantilla. El cliente sigue en la lista.",
                )

        except Exception as e:
            messages.error(request, f"Error enviando control: {e}")

    return redirect("seguimiento_whatsapp")


@login_required
@role_required("ADMIN", "SUPERVISOR", "CAJA", "VENDEDOR", "TALLER")
@lista_wa_asignada
def enviar_renovacion_manual(request, cliente_id):
    cliente = get_object_or_404(Cliente, id=cliente_id)

    if request.method == "POST":
        try:
            # enviar_renovacion_anual() verifica las reglas y registra
            # fecha_ultima_renovacion solo si Meta acepta el mensaje.
            resultado = enviar_renovacion_anual(cliente)

            if resultado:
                messages.success(request, "Recordatorio de renovación enviado correctamente.")
            else:
                messages.error(
                    request,
                    getattr(resultado, "motivo", "")
                    or "No se pudo enviar la renovación.",
                )

        except Exception as e:
            logger.exception("ERROR enviando renovación. cliente_id=%s", cliente_id)
            messages.error(request, f"Error enviando renovación: {e}")

    return redirect("seguimiento_whatsapp")


@login_required
@role_required("ADMIN", "SUPERVISOR", "CAJA", "VENDEDOR")
@lista_wa_asignada
def eliminar_encuesta_manual(request, orden_id):
    orden = get_object_or_404(OrdenTrabajo, id=orden_id)

    if request.method == "POST":
        orden.encuesta_enviada = True
        orden.save(update_fields=["encuesta_enviada"])

        messages.success(request, "Encuesta eliminada de la lista.")

    return redirect("seguimiento_whatsapp")

@login_required
@role_required("ADMIN", "SUPERVISOR", "CAJA", "VENDEDOR")
@lista_wa_asignada
def eliminar_control_menor_manual(request, orden_id):
    orden = get_object_or_404(OrdenTrabajo, id=orden_id)

    if request.method == "POST":
        from core.seguimiento import marcar_controles_menor_del_cliente

        # Marca esta orden y las demás del mismo menor en el rango,
        # para que no vuelva a aparecer con otra orden.
        marcar_controles_menor_del_cliente(orden)

        messages.success(
            request,
            "Control eliminado de la lista."
        )

    return redirect("seguimiento_whatsapp")

@login_required
@role_required("ADMIN", "SUPERVISOR", "CAJA", "VENDEDOR")
@lista_wa_asignada
def eliminar_renovacion_manual(request, cliente_id):
    cliente = get_object_or_404(Cliente, id=cliente_id)

    if request.method == "POST":
        # Retira al cliente de la lista sin contarlo como mensaje enviado:
        # no bloquea la reactivación y vuelve a aparecer si compra de nuevo.
        cliente.renovacion_descartada = timezone.localdate()
        cliente.save(update_fields=["renovacion_descartada"])

        messages.success(request, "Renovación eliminada de la lista.")

    return redirect("seguimiento_whatsapp")


@role_required("ADMIN", "SUPERVISOR", "CAJA", "VENDEDOR")
def buscar_clientes_por_nombre(request):
    texto = request.GET.get("q", "").strip()

    if len(texto) < 2:
        return JsonResponse([], safe=False)

    clientes = (
        Cliente.objects
        .filter(nombre__icontains=texto)
        .order_by("nombre")[:10]
    )

    resultados = []

    for cliente in clientes:
        resultados.append({
            "id": cliente.id,
            "dni": cliente.DNI or "Sin DNI",
            "nombre": cliente.nombre,
            "telefono": cliente.telefono or "",
            "edad": cliente.Edad or "",
        })

    return JsonResponse(resultados, safe=False)








@login_required
@role_required("ADMIN", "SUPERVISOR", "CAJA", "VENDEDOR")
@lista_wa_asignada
def excluir_cliente_reactivacion(request, cliente_id):
    cliente = get_object_or_404(Cliente, id=cliente_id)

    if request.method == "POST":
        cliente.excluir_reactivacion = True
        cliente.save(update_fields=["excluir_reactivacion"])

        messages.success(
            request,
            f"{cliente.nombre} fue excluido de la lista de reactivación."
        )

    return redirect("seguimiento_whatsapp")


def obtener_categoria_reactivacion(monto_maximo):
    """
    Determina la categoría del cliente según su máxima compra
    acumulada en un solo día (misma regla que el listado y el envío).
    """

    from core.seguimiento import categoria_por_monto

    return categoria_por_monto(monto_maximo)


@login_required
@role_required("ADMIN", "SUPERVISOR", "CAJA", "VENDEDOR", "TALLER")
@lista_wa_asignada
def enviar_reactivacion_whatsapp(request, cliente_id):
    if request.method != "POST":
        return redirect("seguimiento_whatsapp")

    try:
        logger.info(
            "Inicio de envío de reactivación. cliente_id=%s",
            cliente_id,
        )

        cliente = get_object_or_404(
            Cliente,
            pk=cliente_id,
        )

        resultado = enviar_reactivacion(cliente)

        if resultado:
            messages.success(
                request,
                "Reactivación enviada correctamente.",
            )
        else:
            messages.error(
                request,
                getattr(resultado, "motivo", "")
                or "No se pudo enviar la reactivación.",
            )

        return redirect("seguimiento_whatsapp")

    except Exception as error:
        logger.exception(
            "ERROR enviando reactivación. cliente_id=%s. Detalle=%s",
            cliente_id,
            error,
        )

        messages.error(
            request,
            f"Error al enviar la reactivación: {error}",
        )

        return redirect("seguimiento_whatsapp")


@require_http_methods(["GET", "POST"])
@role_required("ADMIN", "SUPERVISOR")
def anular_venta(request, ticket_id):
    """
    Anula una venta ya contabilizada, solo si su mes contable y su
    caja siguen abiertos. Sus asientos quedan anulados (visibles en
    el historial) y el recibo se elimina.
    """

    from contabilidad.anulaciones import anular_venta as servicio_anular
    from contabilidad.anulaciones import revisar_anulacion

    ticket = get_object_or_404(
        TicketVenta.objects.select_related("cliente"),
        pk=ticket_id,
    )

    revision = revisar_anulacion(ticket)
    motivo = ""

    if request.method == "POST" and not revision["bloqueos"]:

        motivo = request.POST.get("motivo", "").strip()

        try:
            registro = servicio_anular(
                ticket,
                motivo=motivo,
                usuario=request.user,
                anular_compras=request.POST.get("anular_compras") == "1",
            )

        except ValidationError as error:
            for mensaje in error.messages:
                messages.error(request, mensaje)

        else:
            messages.success(
                request,
                f"Venta {registro.numero_recibo:06d} anulada. Sus asientos quedaron "
                "anulados y los productos volvieron al stock. Ya puedes "
                "registrarla de nuevo correctamente.",
            )
            return redirect("lista_ventas")

    return render(request, "core/anular_venta.html", {
        "ticket": ticket,
        "detalles": ticket.detalles.select_related("producto"),
        "revision": revision,
        "motivo": motivo,
    })
