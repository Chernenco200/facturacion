"""
Cálculos del dashboard de gerencia.

Reglas que se usan en todo el archivo:
- Tickets: desde 2026 solo el sistema nuevo (número < 1,000,000,000);
  antes de 2026, solo el sistema antiguo. Es la misma regla de Puntos IC.
- Montura de marca: la misma regla de Puntos IC (tipo "Monturas de Marca"
  o precio mayor que PV_PRECIO_MARCA).
- Metas: punto de equilibrio, meta mensual y tramos del bono se editan en
  Puntos IC > Configuración.
"""
from __future__ import annotations

import calendar
import unicodedata
from datetime import date, datetime, timedelta
from decimal import Decimal
from statistics import median

from django.db.models import Count, Q, Sum
from django.utils import timezone

from incentivos.params import P
from incentivos.services import (
    MONTURAS,
    TICKET_SISTEMA_ANTIGUO,
    _RE_FOTO,
    _RE_LUNA,
    _RE_MONTURA,
)

from .models import CajaDia, DetalleTicketVenta, OrdenTrabajo, TicketVenta

D0 = Decimal("0")
MESES = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Set", "Oct", "Nov", "Dic"]
MESES_LARGO = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
               "agosto", "setiembre", "octubre", "noviembre", "diciembre"]

PERIODOS = [
    ("hoy", "Hoy"),
    ("semana", "Semana"),
    ("mes", "Mes"),
    ("mes_anterior", "Mes anterior"),
    ("anio", "Año"),
    ("fechas", "Fechas"),
]


# ---------------------------------------------------------------------
# Fechas y filtros
# ---------------------------------------------------------------------

def primer_dia(d):
    return d.replace(day=1)


def ultimo_dia(d):
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


def mes_anterior(d):
    return primer_dia(primer_dia(d) - timedelta(days=1))


def rango_periodo(preset, hoy, desde_txt=None, hasta_txt=None):
    """Devuelve (preset, desde, hasta) con hasta <= hoy."""
    preset = preset if preset in dict(PERIODOS) else "mes"
    if preset == "hoy":
        return preset, hoy, hoy
    if preset == "semana":
        return preset, hoy - timedelta(days=hoy.weekday()), hoy
    if preset == "mes_anterior":
        ini = mes_anterior(hoy)
        return preset, ini, ultimo_dia(ini)
    if preset == "anio":
        return preset, date(hoy.year, 1, 1), hoy
    if preset == "fechas":
        try:
            desde = datetime.strptime(desde_txt or "", "%Y-%m-%d").date()
            hasta = datetime.strptime(hasta_txt or "", "%Y-%m-%d").date()
        except ValueError:
            return "mes", primer_dia(hoy), hoy
        if hasta < desde:
            desde, hasta = hasta, desde
        return preset, desde, min(hasta, hoy)
    return "mes", primer_dia(hoy), hoy


def q_tickets(desde, hasta):
    """Filtro de tickets del rango con la regla de sistema por año."""
    q = Q(pk__in=[])
    for anio in range(desde.year, hasta.year + 1):
        ini = max(desde, date(anio, 1, 1))
        fin = min(hasta, date(anio, 12, 31))
        sistema = Q(numero__lt=TICKET_SISTEMA_ANTIGUO) if anio >= 2026 else Q(numero__gte=TICKET_SISTEMA_ANTIGUO)
        q |= sistema & Q(fecha_emision__gte=ini, fecha_emision__lte=fin)
    return q


def tickets(desde, hasta):
    return TicketVenta.objects.filter(q_tickets(desde, hasta))


def venta(desde, hasta):
    return tickets(desde, hasta).aggregate(s=Sum("total"))["s"] or D0


def f(x):
    return float(x or 0)


# ---------------------------------------------------------------------
# Clasificación de líneas del ticket
# ---------------------------------------------------------------------

def es_montura(det):
    tipo = det.producto.tipo if det.producto_id else None
    if tipo:
        return tipo in MONTURAS
    return bool(_RE_MONTURA.search(det.descripcion or ""))


def es_montura_marca(det, periodo):
    tipo = det.producto.tipo if det.producto_id else None
    return tipo == "Monturas de Marca" or (det.precio or 0) > P("PV_PRECIO_MARCA", periodo)


def es_luna(det):
    if det.producto_id:
        return False
    return bool(_RE_LUNA.search(det.descripcion or ""))


def tipo_digital(desc):
    """'mono', 'multi' o None."""
    d = (desc or "").lower()
    if "digital" not in d:
        return None
    if d.startswith("multifocal") or "progresiv" in d:
        return "multi"
    if d.startswith("monofocal"):
        return "mono"
    return None


def mezcla(desde, hasta):
    """Montura de marca, lunas Blue/foto y lunas digitales del rango."""
    ts = tickets(desde, hasta)
    n_tickets = ts.count()
    total = ts.aggregate(s=Sum("total"))["s"] or D0
    dets = (DetalleTicketVenta.objects.filter(ticket_numero__in=ts)
            .select_related("producto").only("ticket_numero_id", "descripcion", "cantidad", "precio",
                                             "producto_id", "producto__tipo"))
    monturas = marca_u = 0
    marca_monto = D0
    blue_foto = set()
    dig = {"mono": [set(), D0], "multi": [set(), D0]}
    for det in dets:
        cant = det.cantidad or 1
        if es_montura(det):
            monturas += cant
            if es_montura_marca(det, desde):
                marca_u += cant
                marca_monto += (det.precio or 0) * cant
            continue
        if es_luna(det):
            desc = det.descripcion or ""
            if "blue" in desc.lower() or _RE_FOTO.search(desc):
                blue_foto.add(det.ticket_numero_id)
            t = tipo_digital(desc)
            if t:
                dig[t][0].add(det.ticket_numero_id)
                dig[t][1] += (det.precio or 0) * cant
    return {
        "tickets": n_tickets,
        "monturas": monturas,
        "marca_unidades": marca_u,
        "marca_monto": f(marca_monto),
        "marca_pct_unidades": round(100 * marca_u / monturas) if monturas else 0,
        "marca_pct_venta": round(100 * f(marca_monto) / f(total), 1) if total else 0,
        "blue_foto_pct": round(100 * len(blue_foto) / n_tickets) if n_tickets else 0,
        "mono_digital": {"tickets": len(dig["mono"][0]), "monto": f(dig["mono"][1])},
        "multi_digital": {"tickets": len(dig["multi"][0]), "monto": f(dig["multi"][1])},
    }


# ---------------------------------------------------------------------
# Metas del mes
# ---------------------------------------------------------------------

def metas_mes(hasta, hoy):
    """Avance del mes que contiene 'hasta', con proyección si el mes está en curso."""
    ini = primer_dia(hasta)
    fin_mes = ultimo_dia(hasta)
    corte = min(hasta, hoy, fin_mes)
    dias_mes = fin_mes.day
    dias_pasados = corte.day
    v = venta(ini, corte)
    n = tickets(ini, corte).count()
    en_curso = corte < fin_mes
    ritmo = v / dias_pasados if dias_pasados else D0
    proyeccion = ritmo * dias_mes if en_curso else v

    equilibrio = P("DASH_EQUILIBRIO", ini)
    meta = P("DASH_META_MENSUAL", ini)
    tramos = [
        ("Bono 1", P("BONO_T1_VENTA", ini)),
        ("Bono 2", P("BONO_T2_VENTA", ini)),
        ("Bono 3", P("BONO_T3_VENTA", ini)),
    ]
    escala = max([equilibrio, meta, proyeccion, v] + [t[1] for t in tramos]) or Decimal("1")
    escala = escala * Decimal("1.02")

    def pos(x):
        return round(float(x / escala * 100), 1)

    marcas = [{"label": n_, "valor": f(x), "pos": pos(x), "k": f"{f(x) / 1000:.0f}k", "tipo": "bono"}
              for n_, x in tramos]
    marcas.append({"label": "Meta", "valor": f(meta), "pos": pos(meta), "k": f"{f(meta) / 1000:.0f}k",
                   "tipo": "meta"})
    marcas.sort(key=lambda m: m["valor"])

    dias_quedan = dias_mes - dias_pasados
    falta = equilibrio - v
    por_dia = (falta / dias_quedan) if (dias_quedan and falta > 0) else D0

    # Mismo tramo del mes, el año anterior
    try:
        ini_ant = ini.replace(year=ini.year - 1)
        corte_ant = corte.replace(year=corte.year - 1)
    except ValueError:  # 29 de febrero
        ini_ant = ini.replace(year=ini.year - 1)
        corte_ant = date(corte.year - 1, corte.month, 28)
    v_ant = venta(ini_ant, corte_ant)
    vs_ant = round(float((v - v_ant) / v_ant * 100), 1) if v_ant else None

    return {
        "mes": f"{MESES_LARGO[ini.month - 1]} {ini.year}",
        "corte": corte,
        "venta": f(v),
        "tickets": n,
        "dias_mes": dias_mes,
        "dias_pasados": dias_pasados,
        "en_curso": en_curso,
        "proyeccion": f(proyeccion),
        "proyeccion_vs_equilibrio": f(proyeccion - equilibrio),
        "equilibrio": f(equilibrio),
        "equilibrio_pos": pos(equilibrio),
        "meta": f(meta),
        "marcas": marcas,
        "pos_venta": pos(v),
        "pos_proyeccion": pos(proyeccion),
        "ancho_proyeccion": max(0.0, pos(proyeccion) - pos(v)),
        "ritmo": f(ritmo),
        "por_dia_equilibrio": f(por_dia),
        "equilibrio_alcanzado": v >= equilibrio,
        "venta_ant": f(v_ant),
        "vs_ant": vs_ant,
        "diario_equilibrio": f(equilibrio / dias_mes),
    }


# ---------------------------------------------------------------------
# Series
# ---------------------------------------------------------------------

def serie_ventas(desde, hasta):
    """Por día si el rango es corto; por mes si pasa de 62 días."""
    ts = tickets(desde, hasta)
    if (hasta - desde).days <= 62:
        por = {r["fecha_emision"]: r["s"] for r in ts.values("fecha_emision").annotate(s=Sum("total"))}
        out = []
        d = desde
        while d <= hasta:
            out.append({"label": str(d.day), "fecha": d, "valor": f(por.get(d)), "sabado": d.weekday() == 5,
                        "titulo": f"{d:%d/%m}: S/ {f(por.get(d)):,.0f}"})
            d += timedelta(days=1)
        return "dia", out
    out = []
    m = primer_dia(desde)
    while m <= hasta:
        v = venta(max(m, desde), min(ultimo_dia(m), hasta))
        out.append({"label": MESES[m.month - 1], "fecha": m, "valor": f(v), "sabado": False,
                    "titulo": f"{MESES[m.month - 1]} {m.year}: S/ {f(v):,.0f}"})
        m = primer_dia(ultimo_dia(m) + timedelta(days=1))
    return "mes", out


def escalar_barras(serie, extra=0.0, alto=170):
    tope = max([s["valor"] for s in serie] + [extra, 1])
    for s in serie:
        s["h"] = max(2, round(s["valor"] / tope * alto)) if s["valor"] else 2
    return round(extra / tope * alto) if extra else 0


DIAS_SEMANA = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]


def semana_vs_anio_anterior(hasta, hoy, ancho=720, alto=250):
    """
    Semana de lunes a domingo que contiene 'hasta', día por día, contra la misma
    semana del año anterior (364 días antes: mismo día de la semana).
    Devuelve los puntos ya listos para dibujar un gráfico de líneas en SVG.
    """
    lunes = hasta - timedelta(days=hasta.weekday())
    corte = min(hasta, hoy)
    dias = [lunes + timedelta(days=i) for i in range(7)]

    def por_dia(ini, fin):
        return {r["fecha_emision"]: f(r["s"]) for r in
                tickets(ini, fin).values("fecha_emision").annotate(s=Sum("total"))}

    actual = por_dia(lunes, dias[-1])
    previo = por_dia(lunes - timedelta(days=364), dias[-1] - timedelta(days=364))
    filas = []
    for i, d in enumerate(dias):
        d_ant = d - timedelta(days=364)
        filas.append({
            "dia": DIAS_SEMANA[i], "fecha": d, "fecha_ant": d_ant,
            "actual": actual.get(d, 0.0) if d <= corte else None,
            "anterior": previo.get(d_ant, 0.0),
        })

    izq, der, arriba, abajo = 64, 40, 22, 34
    tope = max([x["anterior"] for x in filas] + [x["actual"] or 0 for x in filas] + [1])
    paso_y = 500 if tope <= 3000 else 1000 if tope <= 8000 else 2000
    tope = (int(tope // paso_y) + 1) * paso_y
    w, h = ancho - izq - der, alto - arriba - abajo

    def xy(i, v):
        return round(izq + w * i / 6, 1), round(arriba + h - h * v / tope, 1)

    for i, x in enumerate(filas):
        x["x"], x["y_ant"] = xy(i, x["anterior"])
        x["y_act"] = xy(i, x["actual"])[1] if x["actual"] is not None else None
    lineas_y = [{"y": xy(0, v)[1], "valor": f"{v:,.0f}"} for v in range(0, int(tope) + 1, paso_y)]
    puntos_act = [x for x in filas if x["actual"] is not None]
    total_act = sum(x["actual"] for x in puntos_act)
    total_ant_mismos = sum(x["anterior"] for x in puntos_act)
    return {
        "ancho": ancho, "alto": alto, "izq": izq, "der": ancho - der, "base": arriba + h,
        "filas": filas,
        "lineas_y": lineas_y,
        "linea_act": " ".join(f"{x['x']},{x['y_act']}" for x in puntos_act),
        "linea_ant": " ".join(f"{x['x']},{x['y_ant']}" for x in filas),
        "anio": lunes.year, "anio_ant": (lunes - timedelta(days=364)).year,
        "desde": lunes, "hasta": dias[-1],
        "total_act": total_act,
        "total_ant_mismos": total_ant_mismos,
        "total_ant_semana": sum(x["anterior"] for x in filas),
        "dias_con_dato": len(puntos_act),
        "variacion": round((total_act - total_ant_mismos) / total_ant_mismos * 100, 1) if total_ant_mismos else None,
    }


def ultimos_meses(hasta, hoy, n=6):
    equilibrio = P("DASH_EQUILIBRIO", primer_dia(hasta))
    meses = []
    m = primer_dia(hasta)
    for _ in range(n):
        meses.append(m)
        m = mes_anterior(m)
    meses.reverse()
    filas = []
    for m in meses:
        fin = min(ultimo_dia(m), hoy)
        v = venta(m, fin)
        filas.append({"mes": f"{MESES[m.month - 1]}", "anio": m.year, "valor": f(v),
                      "k": f"S/ {f(v) / 1000:.1f}k", "parcial": fin < ultimo_dia(m),
                      "supera": v >= equilibrio})
    tope = max([x["valor"] for x in filas] + [f(equilibrio)]) * 1.08 or 1
    for x in filas:
        x["w"] = round(x["valor"] / tope * 100, 1)
    return filas, round(f(equilibrio) / tope * 100, 1)


# ---------------------------------------------------------------------
# Vendedores
# ---------------------------------------------------------------------

def _clave_nombre(nombre):
    """'José ' -> 'jose' (para emparejar el vendedor del ticket con el trabajador)."""
    t = unicodedata.normalize("NFKD", (nombre or "").strip().lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def ventas_por_vendedor(desde, hasta, metas):
    from incentivos.models import Trabajador

    filas = (tickets(desde, hasta).values("vendedor")
             .annotate(s=Sum("total"), n=Count("id")).order_by("-s"))
    trabajadores = {_clave_nombre(t.nombre_vendedor): t
                    for t in Trabajador.objects.filter(participa=True) if t.nombre_vendedor}
    # El requisito de venta mínima solo tiene sentido para un mes completo o en curso
    un_mes = desde == primer_dia(desde) and hasta <= ultimo_dia(desde)
    esperado = round(100 * metas["dias_pasados"] / metas["dias_mes"]) if un_mes else None
    req_activo = P("REQ_VENTA_VENDEDOR_ACTIVO", desde)
    minimo_def = P("REQ_VENTA_VENDEDOR_MIN", desde)
    out = []
    for r in filas:
        nombre = (r["vendedor"] or "").strip() or "Sin vendedor"
        t = trabajadores.get(_clave_nombre(nombre))
        minimo = None
        if un_mes and req_activo and t:
            minimo = t.venta_minima_mes if t.venta_minima_mes is not None else minimo_def
        pct = round(f(r["s"]) / f(minimo) * 100) if minimo else None
        if pct is None:
            estado = ""
        elif pct >= 100:
            estado = "Cumplido"
        elif pct >= (esperado or 0):
            estado = "Bien"
        else:
            estado = "Atrasado"
        out.append({
            "nombre": nombre,
            "venta": f(r["s"]),
            "tickets": r["n"],
            "promedio": f(r["s"]) / r["n"] if r["n"] else 0,
            "minimo": f(minimo) if minimo else None,
            "pct": pct,
            "w": min(100, pct) if pct is not None else 0,
            "estado": estado,
        })
    return out, esperado


# ---------------------------------------------------------------------
# Clientes
# ---------------------------------------------------------------------

def clientes(desde, hasta):
    ids = set(tickets(desde, hasta).exclude(cliente=None).values_list("cliente_id", flat=True))
    if not ids:
        return {"nuevos": 0, "recurrentes": 0, "pct_recurrentes": 0}
    previos = set(TicketVenta.objects.filter(cliente_id__in=ids, fecha_emision__lt=desde)
                  .values_list("cliente_id", flat=True))
    rec = len(ids & previos)
    return {"nuevos": len(ids) - rec, "recurrentes": rec, "pct_recurrentes": round(100 * rec / len(ids))}


# ---------------------------------------------------------------------
# Operación
# ---------------------------------------------------------------------

PASOS = [
    ("ts_lab_pedido", "Pedido al laboratorio"),
    ("ts_biselado", "Biselado"),
    ("ts_uv", "Control de calidad"),
    ("ts_listo", "Listo"),
    ("ts_entregado", "Entregado"),
]


def tickets_con_lunas(desde, hasta):
    ids = set()
    dets = (DetalleTicketVenta.objects.filter(ticket_numero__in=tickets(desde, hasta), producto=None)
            .values_list("ticket_numero_id", "descripcion"))
    for tid, desc in dets:
        if _RE_LUNA.search(desc or ""):
            ids.add(tid)
    return ids


def operacion(desde, hasta, ahora):
    ids = tickets_con_lunas(desde, hasta)
    ots = list(OrdenTrabajo.objects.filter(ticket_id__in=ids).select_related("ticket"))
    n = len(ots)
    a_tiempo = 0
    atrasos = []
    for o in ots:
        if not o.ts_listo:
            continue
        d = o.due_datetime()
        if not d:
            continue
        if o.ts_listo <= d:
            a_tiempo += 1
        else:
            atrasos.append((o.ts_listo - d).total_seconds() / 3600)
    medidos = a_tiempo + len(atrasos)

    pasos = []
    for campo, nombre in PASOS:
        c = sum(1 for o in ots if getattr(o, campo))
        pct = round(100 * c / n) if n else 0
        txt = f"{c} de {n}"
        if campo == "ts_entregado":
            por_recoger = sum(1 for o in ots if o.estado == "LISTO")
            if por_recoger:
                txt = f"{c} · {por_recoger} por recoger"
            pct = round(100 * (c + por_recoger) / n) if n else 0
        pasos.append({"nombre": nombre, "pct": pct, "txt": txt, "faltan": n - c,
                      "nivel": "ok" if pct >= 90 else ("medio" if pct >= 80 else "bajo")})
    # El paso que más se olvida (sin contar Entregado, que depende del cliente)
    olvido = max(pasos[:-1], key=lambda p: p["faltan"]) if n else None

    completas = sum(1 for o in ots if all(getattr(o, c) for c, _ in PASOS))

    # Caja: días con ventas del rango que se cerraron con arqueo
    dias_venta = set(tickets(desde, hasta).values_list("fecha_emision", flat=True).distinct())
    cerradas = set(CajaDia.objects.filter(fecha__in=dias_venta, cerrada=True)
                   .exclude(arqueo_efectivo=None).values_list("fecha", flat=True))

    ts = tickets(desde, hasta)
    n_t = ts.count()
    con_cel = ts.exclude(cliente=None).exclude(cliente__telefono=None).exclude(cliente__telefono="").count()

    return {
        "ordenes": n,
        "puntualidad": round(100 * a_tiempo / medidos) if medidos else None,
        "a_tiempo": a_tiempo,
        "medidos": medidos,
        "atrasados": len(atrasos),
        "atraso_tipico_h": round(median(atrasos)) if atrasos else 0,
        "atraso_max_h": round(max(atrasos)) if atrasos else 0,
        "completas": completas,
        "completas_pct": round(100 * completas / n) if n else None,
        "pasos": pasos,
        "olvido": olvido if olvido and olvido["faltan"] else None,
        "caja_dias": len(dias_venta),
        "caja_cerradas": len(cerradas),
        "tickets": n_t,
        "con_celular": con_cel,
        "celular_pct": round(100 * con_cel / n_t) if n_t else None,
    }


def vencidas_sin_terminar(ahora):
    abiertas = (OrdenTrabajo.objects.exclude(estado__in=["LISTO", "ENTREGADO"])
                .filter(fecha_hora_creacion__gte=ahora - timedelta(days=120)).select_related("ticket"))
    return sum(1 for o in abiertas if (o.due_datetime() or ahora) < ahora)


# ---------------------------------------------------------------------
# Todo junto
# ---------------------------------------------------------------------

def datos(preset="mes", desde_txt=None, hasta_txt=None, hoy=None, ahora=None):
    ahora = ahora or timezone.now()
    hoy = hoy or timezone.localdate()
    preset, desde, hasta = rango_periodo(preset, hoy, desde_txt, hasta_txt)

    metas = metas_mes(hasta, hoy)
    ts = tickets(desde, hasta)
    v = ts.aggregate(s=Sum("total"))["s"] or D0
    n = ts.count()

    # Comparación: el mismo número de días justo antes del periodo
    largo = (hasta - desde).days + 1
    if preset in ("mes", "mes_anterior"):
        c_ini = mes_anterior(desde)
        c_fin = ultimo_dia(c_ini)
        comp_txt = MESES[c_ini.month - 1].lower()
    else:
        c_fin = desde - timedelta(days=1)
        c_ini = c_fin - timedelta(days=largo - 1)
        comp_txt = "periodo anterior"
    v_c = venta(c_ini, c_fin)
    n_c = tickets(c_ini, c_fin).count()

    unidad, serie = serie_ventas(desde, hasta)
    linea = metas["diario_equilibrio"] if unidad == "dia" else metas["equilibrio"]
    linea_px = escalar_barras(serie, linea)
    mejor = max(serie, key=lambda s: s["valor"]) if serie else None

    meses, equilibrio_w = ultimos_meses(hasta, hoy)
    vendedores, esperado = ventas_por_vendedor(desde, hasta, metas)

    mz = mezcla(desde, hasta)
    mz_c = mezcla(c_ini, c_fin)
    mz_anio = mezcla(date(hasta.year, 1, 1), hasta)

    op = operacion(desde, hasta, ahora)
    op_c = operacion(c_ini, c_fin, ahora)

    return {
        "preset": preset,
        "desde": desde,
        "hasta": hasta,
        "hoy": hoy,
        "periodos": PERIODOS,
        "metas": metas,
        "venta": f(v),
        "tickets": n,
        "ticket_promedio": f(v) / n if n else 0,
        "comp_txt": comp_txt,
        "ticket_promedio_comp": f(v_c) / n_c if n_c else 0,
        "unidad_serie": unidad,
        "serie": serie,
        "linea_px": linea_px,
        "linea_valor": linea,
        "mejor": mejor if mejor and mejor["valor"] else None,
        "meses": meses,
        "equilibrio_w": equilibrio_w,
        "semana": semana_vs_anio_anterior(hasta, hoy),
        "vendedores": vendedores,
        "esperado": esperado,
        "clientes": clientes(desde, hasta),
        "mezcla": mz,
        "mezcla_comp": mz_c,
        "mezcla_anio": mz_anio,
        "operacion": op,
        "operacion_comp": op_c,
        "vencidas": vencidas_sin_terminar(ahora),
    }
