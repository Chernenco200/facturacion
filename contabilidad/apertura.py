"""
Asiento de apertura de saldos (06/12/2026).

1. Contabilidad › Asiento de apertura › "Descargar plantilla": un Excel con las
   cuentas a llenar y, donde el sistema ya lo sabe, el dato (clientes con saldo
   pendiente, efectivo del último arqueo, valor de las monturas).
2. Se llena con los saldos al día anterior al inicio de la contabilidad
   (30/11/2026), se guarda en Excel y se sube en la misma pantalla.
3. El sistema muestra la vista previa y, al confirmar, registra un asiento de
   tipo APERTURA el día de inicio (01/12/2026). La diferencia entre lo que la
   empresa tiene y lo que debe va a 50101 Capital.

Las monturas (20101) NO van aquí: su apertura la hace el inventario
(restaurar_stock --asiento), con el stock y los costos de cada código.
Subir el Excel otra vez anula el asiento anterior y registra el nuevo.
"""
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from io import BytesIO

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum

ORIGEN = "APERTURA_SALDOS"
CUENTA_CAPITAL = "50101"
CUENTA_MONTURAS = "20101"
CENTIMO = Decimal("0.01")

HOJA = "Apertura"
HOJA_CLIENTES = "Clientes por cobrar"
HOJA_ACTIVOS = "Activos fijos"
HOJA_PROVEEDORES = "Proveedores"

# (código, nombre en la plantilla, lado, de dónde sale el dato, fórmula especial)
CUENTAS = [
    ("ACTIVO", "Lo que la empresa tiene o le deben"),
    ("10101", "Caja (efectivo en el cajón)", "Debe", "Cuenta el efectivo que quedó en la caja al cierre del 30/11.", None),
    ("10401", "Cuenta donde entran Yape y transferencias", "Debe",
     "Saldo al 30/11 del estado de cuenta o del app. Si es una cuenta personal, solo la parte que es de la óptica.", None),
    ("10402", "Cuenta donde deposita el POS (tarjetas)", "Debe",
     "Saldo al 30/11 del estado de cuenta + lo cobrado con tarjeta que el POS aún no depositaba.", None),
    ("12101", "Clientes que deben saldo", "Debe", "Se suma sola: hoja \"Clientes por cobrar\", filas con Sí.", "clientes"),
    ("14101", "Adelantos de sueldo ya pagados", "Debe",
     "Adelantos por Yape que corresponden a sueldos de diciembre o posteriores.", None),
    ("16101", "Préstamos al personal", "Debe", "Lo que un trabajador debe a la óptica (no adelantos de sueldo).", None),
    ("20102", "Lunas oftálmicas en stock", "Debe", "Lunas compradas que aún no se usaron, a precio de compra.", None),
    ("20103", "Lentes de contacto en stock", "Debe", "A precio de compra.", None),
    ("20105", "Estuches y cofres en stock", "Debe", "A precio de compra.", None),
    ("20106", "Accesorios para venta en stock", "Debe", "A precio de compra.", None),
    ("20107", "Líquidos y soluciones en stock", "Debe", "A precio de compra.", None),
    (CUENTA_MONTURAS, "Monturas", "Sistema",
     "NO se llena: la carga el inventario (stock × costo de cada código).", "monturas"),
    ("33601", "Computadoras", "Debe", "Se suma sola: hoja \"Activos fijos\".", "activos"),
    ("33602", "Impresoras", "Debe", "Se suma sola: hoja \"Activos fijos\".", "activos"),
    ("33603", "Equipos POS", "Debe", "Se suma sola: hoja \"Activos fijos\".", "activos"),
    ("33604", "Cámaras de video", "Debe", "Se suma sola: hoja \"Activos fijos\".", "activos"),
    ("33605", "Biseladoras", "Debe", "Se suma sola: hoja \"Activos fijos\".", "activos"),
    ("33606", "Autorrefractómetros", "Debe", "Se suma sola: hoja \"Activos fijos\".", "activos"),
    ("33607", "Cajas de pruebas", "Debe", "Se suma sola: hoja \"Activos fijos\".", "activos"),
    ("33608", "Mobiliario", "Debe", "Se suma sola: hoja \"Activos fijos\".", "activos"),
    ("33609", "Ranuradoras", "Debe", "Se suma sola: hoja \"Activos fijos\".", "activos"),
    ("33610", "Calentadoras", "Debe", "Se suma sola: hoja \"Activos fijos\".", "activos"),
    ("33611", "Pulidoras", "Debe", "Se suma sola: hoja \"Activos fijos\".", "activos"),
    ("33612", "Forópteros", "Debe", "Se suma sola: hoja \"Activos fijos\".", "activos"),
    ("33613", "Otros equipos ópticos", "Debe", "Se suma sola: hoja \"Activos fijos\".", "activos"),
    ("33699", "Otros equipos diversos", "Debe", "Se suma sola: hoja \"Activos fijos\".", "activos"),
    ("PASIVO", "Lo que la empresa debe"),
    ("40111", "IGV por pagar", "Haber", "IGV de noviembre que se paga en diciembre (declaración / contador).", None),
    ("40171", "Impuesto a la renta por pagar", "Haber", "Pago a cuenta de noviembre que se paga en diciembre.", None),
    ("40301", "ESSALUD por pagar", "Haber", "Si hay trabajadores en planilla: lo de noviembre por pagar.", None),
    ("40302", "ONP / AFP por pagar", "Haber", "Retenciones de noviembre por pagar.", None),
    ("41101", "Sueldos por pagar", "Haber", "Sueldos y comisiones de noviembre que todavía no se pagaron.", None),
    ("41102", "Gratificaciones por pagar", "Haber", "Lo acumulado de la gratificación de diciembre, si se paga.", None),
    ("41104", "Liquidaciones por pagar", "Haber", "Liquidaciones pendientes con extrabajadores.", None),
    ("42101", "Proveedores de monturas", "Haber", "Se suma sola: hoja \"Proveedores\".", "proveedores"),
    ("42102", "Proveedores de lunas (laboratorio)", "Haber", "Se suma sola: hoja \"Proveedores\".", "proveedores"),
    ("42103", "Proveedores de lentes de contacto", "Haber", "Se suma sola: hoja \"Proveedores\".", "proveedores"),
    ("42104", "Proveedores de accesorios y estuches", "Haber", "Se suma sola: hoja \"Proveedores\".", "proveedores"),
    ("42105", "Proveedores de procesos (biselado, color…)", "Haber", "Se suma sola: hoja \"Proveedores\".", "proveedores"),
    ("42106", "Otros proveedores", "Haber", "Se suma sola: hoja \"Proveedores\".", "proveedores"),
    ("45101", "Préstamos – cuotas de los próximos 12 meses", "Haber",
     "Del cronograma (p. ej. Compartamos): solo el CAPITAL pendiente, sin intereses.", None),
    ("45102", "Préstamos – cuotas después de 12 meses", "Haber", "Capital pendiente del resto del cronograma.", None),
    ("45201", "Tarjetas de crédito de la empresa", "Haber", "Deuda al 30/11 según el estado de cuenta.", None),
    ("46101", "Otras cuentas por pagar", "Haber", "Otras deudas de la óptica (p. ej. a un familiar).", None),
]


def fecha_inicio():
    from core.kardex import inicio_inventario
    return inicio_inventario() or date(2026, 12, 1)


def _q(valor):
    return Decimal(valor).quantize(CENTIMO, rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------------------
# Datos del sistema
# ---------------------------------------------------------------------------

def clientes_con_saldo(inicio=None):
    from core.models import TicketVenta
    inicio = inicio or fecha_inicio()
    return list(TicketVenta.objects.filter(saldo__gt=0, fecha_emision__lt=inicio)
                .select_related("cliente").order_by("fecha_emision", "numero"))


def efectivo_ultimo_arqueo(inicio=None):
    from core.models import CajaDia
    inicio = inicio or fecha_inicio()
    caja = (CajaDia.objects.filter(fecha__lt=inicio, arqueo_efectivo__isnull=False).order_by("-fecha").first())
    return caja


def valor_monturas():
    """Valor del stock de monturas con su costo (referencia; lo registra el inventario)."""
    from core.models import Producto
    total = Decimal("0")
    for p in Producto.objects.filter(stock__gt=0).only("stock", "precio_compra", "costo_promedio"):
        costo = p.costo_promedio if p.costo_promedio and p.costo_promedio > 0 else (p.precio_compra or 0)
        total += Decimal(p.stock) * Decimal(costo)
    return _q(total)


def asiento_monturas():
    from .models import AsientoContable
    return (AsientoContable.objects.filter(tipo=AsientoContable.TipoAsiento.APERTURA)
            .exclude(origen=ORIGEN).exclude(estado=AsientoContable.Estado.ANULADO).order_by("-id").first())


def asiento_actual():
    from .models import AsientoContable
    return (AsientoContable.objects.filter(origen=ORIGEN).exclude(estado=AsientoContable.Estado.ANULADO)
            .prefetch_related("detalles__cuenta").order_by("-id").first())


# ---------------------------------------------------------------------------
# Plantilla Excel
# ---------------------------------------------------------------------------

def plantilla_excel():
    from openpyxl import Workbook
    from openpyxl.comments import Comment
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.worksheet.datavalidation import DataValidation

    inicio = fecha_inicio()
    corte = inicio - timedelta(days=1)
    F = "Arial"
    titulo = Font(name=F, bold=True, size=14, color="1F3864")
    negrita = Font(name=F, bold=True)
    normal = Font(name=F)
    azul = Font(name=F, color="0000FF")
    gris = Font(name=F, color="808080", italic=True)
    blanco = Font(name=F, bold=True, color="FFFFFF")
    cab = PatternFill("solid", start_color="1F3864")
    grupo = PatternFill("solid", start_color="D9E1F2")
    amarillo = PatternFill("solid", start_color="FFF2CC")
    gris_f = PatternFill("solid", start_color="EDEDED")
    linea = Side(style="thin", color="BFBFBF")
    borde = Border(top=linea, bottom=linea, left=linea, right=linea)
    soles = '"S/ "#,##0.00;[Red]-"S/ "#,##0.00;"-"'
    envolver = Alignment(wrap_text=True, vertical="top")

    wb = Workbook()

    # ---------------- Instrucciones ----------------
    ws = wb.active
    ws.title = "Instrucciones"
    ws.column_dimensions["A"].width = 110
    textos = [
        ("Asiento de apertura – Óptica IC", titulo),
        (f"Saldos al {corte:%d/%m/%Y}. El asiento se registra el {inicio:%d/%m/%Y}, día en que empieza la contabilidad.", normal),
        ("", normal),
        ("Cómo llenarlo", negrita),
        ("1. Hoja \"Apertura\": escribe el saldo en las celdas AMARILLAS (columna D). Si una cuenta no aplica, déjala vacía.", normal),
        ("2. Hoja \"Clientes por cobrar\": viene con los tickets que el sistema tiene con saldo. Marca Sí solo los que de verdad se van a cobrar.", normal),
        ("3. Hoja \"Activos fijos\": un equipo por fila, con su cuenta y lo que vale HOY (no lo que costó). Columna A = Sí.", normal),
        ("4. Hoja \"Proveedores\": cada deuda pendiente con su cuenta. Columna A = Sí.", normal),
        ("5. Las filas de ejemplo dicen \"Ejemplo\" en la columna A y no se suman. Puedes borrarlas.", normal),
        ("6. El capital NO se llena: es la diferencia entre lo que la óptica tiene y lo que debe (se calcula sola).", normal),
        ("7. Las monturas NO se llenan aquí: las registra el inventario con el stock y el costo de cada código.", normal),
        ("", normal),
        ("Cómo entra al sistema", negrita),
        ("8. Guarda el archivo en Excel (así se guardan los resultados de las fórmulas).", normal),
        ("9. Sistema › Contabilidad › Asiento de apertura › Subir Excel › revisa la vista previa › Registrar asiento.", normal),
        ("10. Si luego corriges algo, vuelve a subir el Excel: el asiento anterior se anula y se registra el nuevo.", normal),
        ("", normal),
        ("Colores", negrita),
        ("Amarillo = lo llenas tú · Gris = lo calcula la hoja o lo pone el sistema · Azul = dato traído del sistema.", normal),
    ]
    for i, (t, fuente) in enumerate(textos, start=1):
        c = ws.cell(row=i, column=1, value=t)
        c.font = fuente
        c.alignment = Alignment(wrap_text=True)

    # ---------------- Clientes por cobrar ----------------
    wc = wb.create_sheet(HOJA_CLIENTES)
    cab_c = ["¿Se cobrará?", "N.° ticket", "Fecha", "Cliente", "Total", "A cuenta", "Saldo"]
    wc.append([f"Clientes con saldo pendiente al {corte:%d/%m/%Y} (tickets del sistema)"])
    wc["A1"].font = titulo
    wc.append(["Marca Sí o No en la columna A. Solo se suman las filas con Sí."])
    wc["A2"].font = gris
    wc.append(cab_c)
    for j in range(1, len(cab_c) + 1):
        wc.cell(row=3, column=j).font = blanco
        wc.cell(row=3, column=j).fill = cab
    fila = 4
    for t in clientes_con_saldo(inicio):
        wc.append(["Sí", t.numero, t.fecha_emision, t.cliente.nombre if t.cliente else "",
                   float(t.total), float(t.a_cuenta), float(t.saldo)])
        wc.cell(row=fila, column=1).fill = amarillo
        for j in range(2, 8):
            wc.cell(row=fila, column=j).font = azul
        fila += 1
    ultimo_c = max(fila - 1, 4) + 30
    dv = DataValidation(type="list", formula1='"Sí,No"', allow_blank=True)
    wc.add_data_validation(dv)
    dv.add(f"A4:A{ultimo_c}")
    for r in range(4, ultimo_c + 1):
        wc.cell(row=r, column=3).number_format = "dd/mm/yyyy"
        for j in (5, 6, 7):
            wc.cell(row=r, column=j).number_format = soles
    tot_c = ultimo_c + 2
    wc.cell(row=tot_c, column=4, value="Total a cobrar (Sí)").font = negrita
    wc.cell(row=tot_c, column=7, value=f'=SUMIFS(G4:G{ultimo_c},A4:A{ultimo_c},"Sí")').font = negrita
    wc.cell(row=tot_c, column=7).number_format = soles
    for col, ancho in zip("ABCDEFG", (14, 11, 12, 42, 12, 12, 12)):
        wc.column_dimensions[col].width = ancho
    wc.freeze_panes = "A4"

    # ---------------- Activos fijos ----------------
    wa = wb.create_sheet(HOJA_ACTIVOS)
    wa.append(["Activos fijos (equipos y muebles que se usan, no se venden)"])
    wa["A1"].font = titulo
    wa.append(["Columna A = Sí para que se sume. \"Valor actual\" = lo que vale hoy (precio de segunda mano razonable)."])
    wa["A2"].font = gris
    cab_a = ["¿Incluir?", "Equipo", "Cuenta", "Año de compra", "Costo de compra", "Valor actual"]
    wa.append(cab_a)
    for j in range(1, len(cab_a) + 1):
        wa.cell(row=3, column=j).font = blanco
        wa.cell(row=3, column=j).fill = cab
    wa.append(["Ejemplo", "Biseladora automática", 33605, 2023, 18000, 12000])
    for j in range(1, 7):
        wa.cell(row=4, column=j).font = gris
    ultimo_a = 60
    for r in range(5, ultimo_a + 1):
        for j in range(1, 7):
            wa.cell(row=r, column=j).fill = amarillo
        wa.cell(row=r, column=5).number_format = soles
        wa.cell(row=r, column=6).number_format = soles
    wa.cell(row=4, column=5).number_format = soles
    wa.cell(row=4, column=6).number_format = soles
    dva = DataValidation(type="list", formula1='"Sí,No"', allow_blank=True)
    wa.add_data_validation(dva)
    dva.add(f"A5:A{ultimo_a}")
    cods_activos = [c[0] for c in CUENTAS if len(c) == 5 and c[4] == "activos"]
    dvc = DataValidation(type="list", formula1='"' + ",".join(cods_activos) + '"', allow_blank=True)
    wa.add_data_validation(dvc)
    dvc.add(f"C5:C{ultimo_a}")
    wa.cell(row=3, column=3).comment = Comment(
        "33601 Computadoras, 33602 Impresoras, 33603 POS, 33604 Cámaras, 33605 Biseladoras, "
        "33606 Autorrefractómetros, 33607 Cajas de pruebas, 33608 Mobiliario, 33609 Ranuradoras, "
        "33610 Calentadoras, 33611 Pulidoras, 33612 Forópteros, 33613 Otros equipos ópticos, "
        "33699 Otros equipos diversos", "Óptica IC")
    for col, ancho in zip("ABCDEF", (11, 40, 10, 14, 16, 16)):
        wa.column_dimensions[col].width = ancho
    wa.freeze_panes = "A4"

    # ---------------- Proveedores ----------------
    wp = wb.create_sheet(HOJA_PROVEEDORES)
    wp.append([f"Deudas con proveedores al {corte:%d/%m/%Y}"])
    wp["A1"].font = titulo
    wp.append(["Una fila por deuda. Columna A = Sí para que se sume."])
    wp["A2"].font = gris
    cab_p = ["¿Incluir?", "Proveedor", "Cuenta", "Detalle (factura, guía…)", "Monto que se debe"]
    wp.append(cab_p)
    for j in range(1, len(cab_p) + 1):
        wp.cell(row=3, column=j).font = blanco
        wp.cell(row=3, column=j).fill = cab
    wp.append(["Ejemplo", "Laboratorio de lunas", 42102, "Lunas de la 2.ª quincena de noviembre", 1250])
    for j in range(1, 6):
        wp.cell(row=4, column=j).font = gris
    wp.cell(row=4, column=5).number_format = soles
    ultimo_p = 50
    for r in range(5, ultimo_p + 1):
        for j in range(1, 6):
            wp.cell(row=r, column=j).fill = amarillo
        wp.cell(row=r, column=5).number_format = soles
    dvp = DataValidation(type="list", formula1='"Sí,No"', allow_blank=True)
    wp.add_data_validation(dvp)
    dvp.add(f"A5:A{ultimo_p}")
    cods_prov = [c[0] for c in CUENTAS if len(c) == 5 and c[4] == "proveedores"]
    dvq = DataValidation(type="list", formula1='"' + ",".join(cods_prov) + '"', allow_blank=True)
    wp.add_data_validation(dvq)
    dvq.add(f"C5:C{ultimo_p}")
    wp.cell(row=3, column=3).comment = Comment(
        "42101 Monturas, 42102 Lunas, 42103 Lentes de contacto, 42104 Accesorios y estuches, "
        "42105 Procesos ópticos, 42106 Otros", "Óptica IC")
    for col, ancho in zip("ABCDE", (11, 32, 10, 40, 18)):
        wp.column_dimensions[col].width = ancho
    wp.freeze_panes = "A4"

    # ---------------- Apertura (la que se sube) ----------------
    wap = wb.create_sheet(HOJA, 1)
    wap.append([f"Asiento de apertura – saldos al {corte:%d/%m/%Y}"])
    wap["A1"].font = titulo
    wap.append(["Llena las celdas amarillas. Lo gris se calcula solo. No cambies los códigos de la columna A."])
    wap["A2"].font = gris
    cab_ap = ["Código", "Cuenta", "Lado", "Saldo (S/)", "De dónde sale el dato", "Dato del sistema (referencia)"]
    wap.append(cab_ap)
    for j in range(1, 7):
        wap.cell(row=3, column=j).font = blanco
        wap.cell(row=3, column=j).fill = cab
    arqueo = efectivo_ultimo_arqueo(inicio)
    r = 4
    filas_debe, filas_haber = [], []
    for item in CUENTAS:
        if len(item) == 2:
            wap.cell(row=r, column=1, value=item[0]).font = negrita
            wap.cell(row=r, column=2, value=item[1]).font = negrita
            for j in range(1, 7):
                wap.cell(row=r, column=j).fill = grupo
            r += 1
            continue
        codigo, nombre, lado, fuente, especial = item
        wap.cell(row=r, column=1, value=codigo).font = normal
        wap.cell(row=r, column=2, value=nombre).font = normal
        wap.cell(row=r, column=3, value=lado).font = normal
        celda = wap.cell(row=r, column=4)
        celda.number_format = soles
        wap.cell(row=r, column=5, value=fuente).font = gris
        wap.cell(row=r, column=5).alignment = envolver
        if especial == "clientes":
            celda.value = f"='{HOJA_CLIENTES}'!G{tot_c}"
            celda.fill = gris_f
        elif especial == "activos":
            celda.value = (f"=SUMIFS('{HOJA_ACTIVOS}'!F$5:F${ultimo_a},'{HOJA_ACTIVOS}'!C$5:C${ultimo_a},A{r},"
                           f"'{HOJA_ACTIVOS}'!A$5:A${ultimo_a},\"Sí\")")
            celda.fill = gris_f
        elif especial == "proveedores":
            celda.value = (f"=SUMIFS('{HOJA_PROVEEDORES}'!E$5:E${ultimo_p},'{HOJA_PROVEEDORES}'!C$5:C${ultimo_p},A{r},"
                           f"'{HOJA_PROVEEDORES}'!A$5:A${ultimo_p},\"Sí\")")
            celda.fill = gris_f
        elif especial == "monturas":
            for j in range(1, 7):
                wap.cell(row=r, column=j).fill = gris_f
            ref = wap.cell(row=r, column=6, value=f"Stock × costo hoy: S/ {valor_monturas():,.2f}")
            ref.font = azul
        else:
            celda.fill = amarillo
            celda.font = azul
        if codigo == "10101" and arqueo:
            wap.cell(row=r, column=6, value=f"Arqueo del {arqueo.fecha:%d/%m}: S/ {arqueo.arqueo_efectivo:,.2f}").font = azul
        if codigo == "12101":
            wap.cell(row=r, column=6,
                     value=f"{len(clientes_con_saldo(inicio))} tickets con saldo en el sistema").font = azul
        if lado == "Debe":
            filas_debe.append(r)
        elif lado == "Haber":
            filas_haber.append(r)
        for j in range(1, 7):
            wap.cell(row=r, column=j).border = borde
        r += 1

    r += 1
    sum_debe = "+".join(f"D{x}" for x in filas_debe)
    sum_haber = "+".join(f"D{x}" for x in filas_haber)
    resumen = [
        ("Total de lo que la óptica tiene (sin monturas)", f"={sum_debe}"),
        ("Total de lo que la óptica debe", f"={sum_haber}"),
        ("50101 Capital (cuadre): tiene − debe", f"=D{r}-D{r + 1}"),
    ]
    for i, (txt, formula) in enumerate(resumen):
        wap.cell(row=r + i, column=2, value=txt).font = negrita
        c = wap.cell(row=r + i, column=4, value=formula)
        c.font = negrita
        c.number_format = soles
        c.fill = gris_f
    wap.cell(row=r + 2, column=5,
             value="Va al Haber de 50101. Las monturas suman aparte, con su propio asiento.").font = gris
    for col, ancho in zip("ABCDEF", (10, 44, 9, 16, 62, 34)):
        wap.column_dimensions[col].width = ancho
    wap.freeze_panes = "A4"

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Lectura del Excel lleno
# ---------------------------------------------------------------------------

def leer_excel(archivo):
    """Devuelve [(codigo, nombre, lado, monto)] con montos distintos de cero."""
    from openpyxl import load_workbook

    try:
        wb = load_workbook(archivo, data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise ValidationError(f"No se pudo leer el Excel: {exc}")
    if HOJA not in wb.sheetnames:
        raise ValidationError(f"El Excel no tiene la hoja \"{HOJA}\". Usa la plantilla del sistema.")
    ws = wb[HOJA]
    filas, errores, sin_valor = [], [], []
    for numero, fila in enumerate(ws.iter_rows(min_row=4, max_col=4, values_only=True), start=4):
        codigo, nombre, lado, monto = (list(fila) + [None] * 4)[:4]
        if codigo is None or lado not in ("Debe", "Haber", "Sistema"):
            continue
        codigo = str(codigo).strip().split(".")[0]
        if not codigo.isdigit():
            continue
        if lado == "Sistema":
            continue
        if monto in (None, ""):
            continue
        try:
            monto = _q(Decimal(str(monto)))
        except (InvalidOperation, ValueError):
            errores.append(f"Fila {numero} ({codigo}): \"{monto}\" no es un número.")
            continue
        if monto == 0:
            continue
        if codigo == CUENTA_MONTURAS:
            errores.append("Las monturas (20101) no se cargan aquí: las registra el inventario.")
            continue
        filas.append((codigo, str(nombre or ""), lado, monto))
    # ¿Fórmulas sin resultado? (archivo nunca abierto en Excel)
    if hasattr(archivo, "seek"):
        archivo.seek(0)
        wf = load_workbook(archivo)[HOJA]
        wv = ws
        for numero in range(4, wf.max_row + 1):
            f = wf.cell(row=numero, column=4).value
            if isinstance(f, str) and f.startswith("=") and wv.cell(row=numero, column=4).value is None \
                    and wf.cell(row=numero, column=3).value in ("Debe", "Haber"):
                sin_valor.append(str(wf.cell(row=numero, column=1).value))
    if sin_valor:
        errores.append("Las fórmulas no tienen resultado (" + ", ".join(sin_valor[:5]) + "…). "
                       "Abre el archivo en Excel, guárdalo y vuelve a subirlo.")
    if errores:
        raise ValidationError(errores)
    if not filas:
        raise ValidationError("El Excel no tiene ningún saldo. Llena la hoja \"Apertura\".")
    return filas


def construir_lineas(filas):
    """Agrega 50101 Capital por la diferencia. Devuelve (lineas, capital)."""
    from .models import CuentaContable

    codigos = {f[0] for f in filas} | {CUENTA_CAPITAL}
    cuentas = {c.codigo: c for c in CuentaContable.objects.filter(codigo__in=codigos)}
    errores = []
    for cod in sorted(codigos):
        c = cuentas.get(cod)
        if not c:
            errores.append(f"La cuenta {cod} no existe en el plan contable.")
        elif not c.activo or not c.acepta_movimientos:
            errores.append(f"La cuenta {cod} está inactiva o no acepta movimientos.")
    if errores:
        raise ValidationError(errores)

    lineas = []
    for codigo, nombre, lado, monto in filas:
        debe, haber = (monto, Decimal("0")) if lado == "Debe" else (Decimal("0"), monto)
        if monto < 0:  # saldo en contra: va al otro lado
            debe, haber = -haber, -debe
        lineas.append({"cuenta": cuentas[codigo], "descripcion": nombre or cuentas[codigo].nombre,
                       "debe": debe, "haber": haber})
    total_debe = sum(l["debe"] for l in lineas)
    total_haber = sum(l["haber"] for l in lineas)
    capital = total_debe - total_haber
    if capital:
        lineas.append({"cuenta": cuentas[CUENTA_CAPITAL], "descripcion": "Capital (diferencia de apertura)",
                       "debe": -capital if capital < 0 else Decimal("0"),
                       "haber": capital if capital > 0 else Decimal("0")})
    return lineas, capital


@transaction.atomic
def registrar(filas):
    from .models import AsientoContable, DetalleAsiento, PeriodoContable
    from .services import contabilizar_asiento, ultimo_numero_asiento

    lineas, _ = construir_lineas(filas)
    fecha = fecha_inicio()
    periodo = PeriodoContable.objects.filter(anio=fecha.year, mes=fecha.month).first()
    if not periodo:
        raise ValidationError(f"No existe el período contable {fecha:%m/%Y}. Créalo primero.")
    if periodo.estado == PeriodoContable.Estado.CERRADO:
        raise ValidationError(f"El período {periodo} está cerrado.")

    previo = asiento_actual()
    if previo:
        previo.estado = AsientoContable.Estado.ANULADO
        previo.save(update_fields=["estado", "actualizado_en"])

    asiento = AsientoContable.objects.create(
        numero=(ultimo_numero_asiento(periodo) or 0) + 1, fecha=fecha, periodo=periodo,
        tipo=AsientoContable.TipoAsiento.APERTURA,
        glosa=f"Asiento de apertura - saldos al {fecha - timedelta(days=1):%d/%m/%Y}",
        estado=AsientoContable.Estado.BORRADOR, origen=ORIGEN,
    )
    for i, l in enumerate(lineas, start=1):
        DetalleAsiento.objects.create(asiento=asiento, secuencia=i, cuenta=l["cuenta"], descripcion=l["descripcion"][:200],
                                      debe=l["debe"], haber=l["haber"], referencia="Apertura")
    contabilizar_asiento(asiento)
    return asiento, previo


def filas_a_sesion(filas):
    return [[c, n, l, str(m)] for c, n, l, m in filas]


def filas_de_sesion(datos):
    return [(c, n, l, Decimal(m)) for c, n, l, m in datos or []]
