"""
Reglas del bot de WhatsApp que no necesitan a OpenAI (09/12/2026).

Salen de revisar las conversaciones del 15/11 al 09/12:
- Los clientes mandan su DNI/RUC para la boleta y el bot les pedía el ticket.
- Un número de ticket suelto ("002637") a veces volvía a pedir el ticket.
- A un 👍 tras el aviso de compra se respondía "nos alegra que todo vaya
  bien con tus lentes" (aún no los tenían).
- Respuestas automáticas de otros negocios recibían respuesta del bot.
- Cadenas de "gracias" / "👍" sin fin.
- El horario se daba completo aunque preguntaran "¿hoy atienden?".
"""
import re
from datetime import datetime, timedelta

from django.utils import timezone

# ---------------------------------------------------------------------------
# Textos
# ---------------------------------------------------------------------------

def _limpio(texto):
    return (texto or "").replace("️", "").replace("‍", "").strip()


def _minus(texto):
    t = _limpio(texto).lower()
    for a, b in (("á", "a"), ("é", "e"), ("í", "i"), ("ó", "o"), ("ú", "u")):
        t = t.replace(a, b)
    return t


# ---------------------------------------------------------------------------
# Respuestas automáticas de otros negocios (no se contestan)
# ---------------------------------------------------------------------------

_AUTORESPUESTA = [
    r"gracias por comunicarte con nosotros",
    r"en breve (te )?(responderemos|atenderemos|te responderemos)",
    r"somos una tienda de",
    r"tu asesora? de viajes",
    r"clases de guitarra",
    r"bienvenid[oa]\(?a?\)?!? gracias por",
    r"este es un mensaje automatico",
    r"respuesta automatica",
    r"no estamos disponibles en este momento",
]


def es_autorespuesta_externa(texto):
    t = _minus(texto)
    return len(t) > 25 and any(re.search(p, t) for p in _AUTORESPUESTA)


# ---------------------------------------------------------------------------
# DNI / CE / RUC para el comprobante
# ---------------------------------------------------------------------------

def documento_identidad(texto):
    """
    ('DNI'|'RUC'|'CE', número) si el mensaje es básicamente un documento;
    None si no. Un DNI son 8 dígitos; un RUC 11 que empiezan con 10, 15, 17 o 20;
    un carné de extranjería se reconoce si dice "CE" o "carnet".
    """
    t = _minus(texto)
    if len(t) > 60:
        return None
    sin_espacios = re.sub(r"[\s.\-:]", "", t)
    m = re.search(r"(?<!\d)(\d{8,12})(?!\d)", sin_espacios)
    if not m:
        return None
    num = m.group(1)
    resto = re.sub(r"\d", "", sin_espacios)
    resto = re.sub(r"(dni|ruc|ce|carnet|deextranjeria|extranjeria|boleta|factura|mi|numero|nro|n°|de|con|el|para|la|es)", "", resto)
    if len(resto) > 6:  # hay más texto: que lo interprete el resto del bot
        return None
    if "ruc" in t or (len(num) == 11 and num[:2] in ("10", "15", "17", "20")):
        return ("RUC", num) if len(num) == 11 else None
    if re.search(r"(?<![a-z])ce(?![a-z])|carnet|extranjeria", t):
        return ("CE", num)
    if len(num) == 8:
        return ("DNI", num)
    return None


def respuesta_documento(tipo, numero):
    comprobante = "factura" if tipo == "RUC" else "boleta"
    oculto = "*" * (len(numero) - 4) + numero[-4:]
    return (
        f"¡Gracias! 😊 Recibimos tu {tipo} {oculto}.\n\n"
        f"Te enviaremos tu {comprobante} electrónica por este mismo chat."
    )


# ---------------------------------------------------------------------------
# Número de ticket suelto
# ---------------------------------------------------------------------------

def numero_ticket_suelto(texto):
    """
    '002637', '2637', 'ticket 2637', 'N° 002637', '#2637' -> 2637.
    El ejemplo del bot (000123 / 123) no cuenta.
    """
    t = _minus(texto)
    m = re.fullmatch(r"(?:ticket|tiket|n[°ºo]\.?|nro\.?|#)?\s*(\d{3,6})", t)
    if not m:
        return None
    n = int(m.group(1))
    if n in (0, 123):
        return None
    return n


# ---------------------------------------------------------------------------
# Acuses cortos: 👍, ok, sí, gracias…
# ---------------------------------------------------------------------------

_ACUSES = {
    "ok", "okey", "okay", "oki", "ok.", "si", "sii", "sip", "ya", "listo", "perfecto", "dale",
    "gracias", "muchas gracias", "ok gracias", "listo gracias", "perfecto gracias", "si gracias",
    "gracias!", "ok, gracias", "ya gracias", "muy amable", "muy amable gracias", "de acuerdo",
    "entendido", "excelente", "genial", "bien", "esta bien", "ok listo",
}


def es_acuse(texto):
    t = _minus(texto).rstrip("!.¡ ")
    if not t:
        return False
    if t in _ACUSES:
        return True
    sin_emoji = re.sub(r"[\U0001F300-\U0001FAFF☀-➿\U0001F3FB-\U0001F3FF]", "", t).strip()
    if not sin_emoji:  # solo emojis: 👍 🙏 😊 🫂
        return True
    return sin_emoji.rstrip("!. ") in _ACUSES


# ---------------------------------------------------------------------------
# Qué fue lo último que le mandó la óptica
# ---------------------------------------------------------------------------

AVISOS = [
    ("COMPRA", "Gracias por tu compra en Óptica IC"),
    ("LISTO", "ya están listos ✅"),
    ("ENCUESTA", "Esperamos que estés disfrutando"),
    ("REACTIVACION", "Ha pasado un año desde tu compra"),
    ("REACTIVACION", "clientes premium"),
    ("CONTROL", "se cumplen 6 meses"),
]

CORTESIAS = (
    "¡Con gusto! 😊",
    "¡Gracias! 😊 Te avisaremos",
    "¡Gracias! 😊 Te esperamos",
    "¡Gracias! 😊 Cuando quieras",
    "¡Muchas gracias por confirmarnos!",
)


def ultimo_saliente(numero, variantes=None):
    from .models import MensajeWhatsApp

    numeros = variantes or [numero]
    return (MensajeWhatsApp.objects.filter(numero__in=numeros).exclude(tipo="ENTRANTE")
            .order_by("-creado", "-pk").first())


def tipo_de_mensaje(texto):
    texto = texto or ""
    for clave, marca in AVISOS:
        if marca in texto:
            return clave
    if texto.startswith(CORTESIAS):
        return "CORTESIA"
    return None


AFIRMACIONES = {"si", "sii", "sip", "ya", "dale", "ok", "okey", "oki", "de acuerdo", "listo"}


def es_solo_afirmacion(texto):
    return _minus(texto).rstrip("!.¡ ") in AFIRMACIONES


def respuesta_a_acuse(tipo, horario_hoy=""):
    if tipo == "ENCUESTA":
        return ("¡Muchas gracias por confirmarnos! 😊\n\n"
                "Nos alegra saber que todo va bien con tus lentes.\n\n"
                "¡Gracias por confiar en Óptica IC!")
    if tipo == "COMPRA":
        return "¡Gracias! 😊 Te avisaremos por aquí apenas tus lentes estén listos."
    if tipo == "LISTO":
        return "¡Gracias! 😊 Te esperamos en tienda." + (f" {horario_hoy}" if horario_hoy else "")
    if tipo in ("REACTIVACION", "CONTROL"):
        return "¡Gracias! 😊 Cuando quieras, escríbenos «cita» y te separamos un espacio."
    return "¡Con gusto! 😊"


# ---------------------------------------------------------------------------
# Horario de hoy
# ---------------------------------------------------------------------------

def horario_hoy(momento=None):
    """'Hoy lunes (feriado) atendemos de 10:30 a. m. a 6:00 p. m.; ahora estamos abiertos.'"""
    try:
        from incentivos.horario import DIAS, _texto_hora, es_feriado, horario_del_dia, tienda_abierta

        from zoneinfo import ZoneInfo

        momento = (momento or timezone.now()).astimezone(ZoneInfo("America/Lima"))
        hoy = momento.date()
        ini, fin = horario_del_dia(hoy)
        abierta, proxima = tienda_abierta(momento)
        dia = DIAS[hoy.weekday()] + (" (feriado)" if es_feriado(hoy) else "")
        ahora = momento.time()
        if abierta:
            estado = "ahora estamos abiertos"
        elif ahora < ini:
            estado = f"abrimos {proxima}"
        else:
            estado = f"ya cerramos; abrimos {proxima}"
        return f"Hoy {dia} atendemos de {_texto_hora(ini)} a {_texto_hora(fin)}; {estado}."
    except Exception:  # noqa: BLE001
        return ""


def mensaje_horario(momento=None):
    hoy = horario_hoy(momento)
    general = ("Nuestro horario de atención es:\n\n"
               "Lunes a sábado: 9:00 a. m. a 7:45 p. m.\n"
               "Domingos y feriados: 10:30 a. m. a 6:00 p. m.")
    return f"{hoy}\n\n{general}" if hoy else general


def pregunta_horario(texto):
    t = _minus(texto)
    if "horario" in t or re.search(r"\b(atienden|atendien|abren|abre|cierran|cierra|atencion)\b", t):
        return True
    if re.search(r"(hasta|a|desde) que hora", t) and not re.search(r"lente|pedido|listo|recog|entreg|ticket", t):
        return True
    return False


# ---------------------------------------------------------------------------
# Entrega prometida
# ---------------------------------------------------------------------------

def entrega_prometida(ticket):
    """datetime aware de la entrega prometida, o None si no se puede leer."""
    from core.horas import leer_hora

    try:
        f = datetime.strptime((ticket.fecha_entrega or "").strip(), "%d/%m/%Y").date()
    except ValueError:
        return None
    h = leer_hora(ticket.hora_entrega, estricto=False)
    if h is None:
        return timezone.make_aware(datetime.combine(f, datetime.max.time().replace(microsecond=0)))
    return timezone.make_aware(datetime.combine(f, h))


def entrega_vencida(ticket, momento=None):
    p = entrega_prometida(ticket)
    return bool(p and (momento or timezone.now()) > p + timedelta(minutes=10))


# ---------------------------------------------------------------------------
# Datos de una cita: ¿parece de verdad una cita?
# ---------------------------------------------------------------------------

def parecen_datos_de_cita(texto):
    t = _minus(texto)
    if "?" in t and not re.search(r"\d", t):
        return False
    if re.search(r"precio|cuanto|costo|cotiz", t):
        return False
    return True


# ---------------------------------------------------------------------------
# Pedidos del cliente que escribe (por su celular)
# ---------------------------------------------------------------------------

ESTADOS_TEXTO = {
    "LAB_PEDIDO": "🏭 Pedido enviado a laboratorio",
    "LAB_EN_PROCESO": "🔬 En proceso de fabricación",
    "BISELADO": "🔧 En taller de biselado",
    "UV": "🔍 En control de calidad",
    "LISTO": "✅ Listo para recoger",
    "ENTREGADO": "📦 Entregado",
}


def pedidos_del_celular(numero):
    from core.models import Cliente, OrdenTrabajo

    from .models import numero_normalizado

    n = numero_normalizado(numero)
    nueve = n[2:] if n.startswith("51") else n
    clientes = list(Cliente.objects.filter(telefono__in=[nueve, n, "+" + n])[:5])
    if not clientes:
        return []
    return list(OrdenTrabajo.objects.select_related("ticket").filter(ticket__cliente__in=clientes)
                .exclude(estado="ENTREGADO").order_by("-ticket__fecha_emision", "-pk")[:3])


def texto_estado_orden(orden, momento=None):
    """Bloque de texto del estado de una orden; y si la entrega prometida ya pasó."""
    t = orden.ticket
    estado = ESTADOS_TEXTO.get(orden.estado, f"📌 {orden.get_estado_display()}")
    lineas = [f"Ticket N° {t.numero}", f"Estado actual: {estado}"]
    vencida = False
    if orden.estado == "LISTO":
        lineas.append("Tus lentes ya están listos. Puedes acercarte a recogerlos 😊")
    elif orden.estado != "ENTREGADO":
        p = entrega_prometida(t)
        if p:
            from core.horas import formatear_hora

            local = timezone.localtime(p)
            cuando = "hoy" if local.date() == timezone.localdate() else f"el {local:%d/%m}"
            if entrega_vencida(t, momento):
                vencida = True
                lineas.append(f"La entrega estaba prevista para {cuando} a las {formatear_hora(local.time())}. "
                              "Te pedimos disculpas por la demora: un asesor te confirmará la hora en breve.")
            else:
                lineas.append(f"Entrega prevista: {cuando} a las {formatear_hora(local.time())}.")
        else:
            lineas.append("Seguimos trabajando en tu pedido. Te avisaremos cuando esté listo.")
    return "\n".join(lineas), vencida
