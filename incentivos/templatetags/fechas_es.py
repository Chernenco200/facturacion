"""Fechas en castellano sin cambiar el idioma de todo el sistema."""
from django import template

register = template.Library()

DIAS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "setiembre",
         "octubre", "noviembre", "diciembre"]


@register.filter
def dia_es(fecha, largo=3):
    """date -> 'Dom' (o 'Do' con largo=2)."""
    try:
        return DIAS[fecha.weekday()][: int(largo)]
    except (AttributeError, TypeError, ValueError):
        return ""


@register.filter
def mes_es(fecha):
    """date -> 'Diciembre 2026'."""
    try:
        return f"{MESES[fecha.month - 1].capitalize()} {fecha.year}"
    except (AttributeError, TypeError):
        return ""


@register.filter
def hora_corta(h):
    """09:00 -> '9'; 19:45 -> '19:45'."""
    try:
        return f"{h.hour}" if not h.minute else f"{h.hour}:{h.minute:02d}"
    except AttributeError:
        return ""
