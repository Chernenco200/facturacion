"""
Dashboard de gerencia (solo Administrador y Supervisor).

Los cálculos están en core/dashboard_datos.py. Esta vista solo arma la
página; /dashboard/data/ devuelve los mismos datos en JSON.
"""
from __future__ import annotations

from datetime import date

from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import redirect, render

from . import dashboard_datos

ROLES_DASHBOARD = ("ADMIN", "SUPERVISOR")

# A dónde va cada rol cuando entra al sistema (el login manda al dashboard)
INICIO_POR_ROL = {
    "VENDEDOR": "registrar_venta",
    "CAJA": "registrar_venta",
    "TALLER": "operador_ordenes",
}


def puede_ver_dashboard(user):
    if user.is_superuser:
        return True
    rol = getattr(getattr(user, "profile", None), "rol", None)
    return rol in ROLES_DASHBOARD


def _datos(request):
    return dashboard_datos.datos(
        preset=request.GET.get("periodo") or "mes",
        desde_txt=request.GET.get("desde"),
        hasta_txt=request.GET.get("hasta"),
    )


@login_required
def dashboard(request):
    if not puede_ver_dashboard(request.user):
        rol = getattr(getattr(request.user, "profile", None), "rol", None)
        destino = INICIO_POR_ROL.get(rol)
        if destino:
            return redirect(destino)
        return HttpResponseForbidden("No tienes permisos para acceder a esta sección.")
    return render(request, "core/dashboard.html", {"d": _datos(request)})


def _json(x):
    if isinstance(x, date):
        return x.isoformat()
    if isinstance(x, dict):
        return {k: _json(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_json(v) for v in x]
    return x


@login_required
def dashboard_data(request):
    if not puede_ver_dashboard(request.user):
        return HttpResponseForbidden("No tienes permisos para acceder a esta sección.")
    return JsonResponse(_json(_datos(request)))
