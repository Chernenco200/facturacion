from django import template

register = template.Library()


@register.filter
def soles(valor, decimales=0):
    """12345.6 -> 'S/ 12,346'."""
    try:
        n = float(valor or 0)
    except (TypeError, ValueError):
        return valor
    signo = "−" if n < 0 else ""
    return f"{signo}S/ {abs(n):,.{int(decimales)}f}"


@register.filter
def miles(valor):
    """12345 -> '12,345'."""
    try:
        return f"{float(valor or 0):,.0f}"
    except (TypeError, ValueError):
        return valor


@register.filter
def absoluto(valor):
    try:
        return abs(valor)
    except TypeError:
        return valor
