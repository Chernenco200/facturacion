from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from functools import wraps

def role_required(*allowed_roles):
    def decorator(view_func):
        @login_required
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            # El superusuario entra a todo
            if request.user.is_superuser:
                return view_func(request, *args, **kwargs)
            profile = getattr(request.user, "profile", None)
            rol = getattr(profile, "rol", None)
            if rol in allowed_roles:
                return view_func(request, *args, **kwargs)
            return HttpResponseForbidden("No tienes permisos para acceder a esta sección.")
        return _wrapped
    return decorator


def es_admin(user):
    """Administrador del sistema: rol ADMIN o superusuario."""
    if not getattr(user, "is_authenticated", False):
        return False
    if user.is_superuser:
        return True
    return (getattr(getattr(user, "profile", None), "rol", "") or "").upper() == "ADMIN"
