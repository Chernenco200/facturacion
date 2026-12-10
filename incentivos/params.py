"""
Parámetros de Puntos IC con sus valores iniciales.

Los valores se cambian desde la pantalla /incentivos/configuracion/
(se guarda una fila nueva con fecha de vigencia; nunca se borra la anterior).
Si un parámetro no existe en la base, se usa el valor por defecto de aquí.
"""
from datetime import time
from decimal import Decimal


# clave: (valor por defecto, tipo, descripción)
DEFAULTS = {
    # Meta diaria
    "META_BASE": ("50", "dec", "Meta base de puntos (lunes a viernes y domingo)"),
    "META_BASE_SABADO": ("20", "dec", "Meta base del sábado"),
    "META_POR_TICKET": ("7", "dec", "Puntos que se descuentan de la meta por cada ticket del día"),
    "META_MINIMA": ("10", "dec", "Meta mínima del día"),
    # Pago
    "PAGO_PUNTO_NORMAL": ("0.25", "dec", "S/ por punto hasta la suma de metas del mes"),
    "PAGO_PUNTO_ALTO": ("0.40", "dec", "S/ por punto por encima de la suma de metas"),
    "PAGO_TOPE": ("450", "dec", "Tope de pago por persona y mes (S/)"),
    # Requisitos
    "REQ_DIAS_CUMPLIDOS_PCT": ("90", "dec", "% mínimo de días cumplidos sobre días trabajados"),
    "REQ_FOTOS_MIN": ("80", "int", "Monturas publicadas y aprobadas por mes (si aún hay monturas sin fotos)"),
    "REQ_VENTA_VENDEDOR_ACTIVO": ("1", "bool", "Exigir una venta mínima del mes por vendedor"),
    "REQ_VENTA_VENDEDOR_MIN": ("10000", "dec", "Venta mínima del mes por vendedor, con IGV (si no tiene un monto propio en Trabajadores)"),
    "REQ_TICKETS_ACTIVO": ("0", "bool", "Exigir un mínimo de tickets por vendedor en el mes (reemplazado por la venta mínima)"),
    "REQ_TICKETS_MIN": ("78", "int", "Tickets mínimos por vendedor en el mes"),
    "REQ_TICKETS_MONTO": ("100", "dec", "Solo cuentan tickets por más de este monto (S/)"),
    "REQ_VENTA_ACTIVO": ("0", "bool", "Exigir venta de la tienda mayor que el mismo mes del año anterior"),
    "REQ_CAJA_ACTIVO": ("0", "bool", "Exigir caja sin diferencias sin justificar"),
    "REQ_LISTO_ACTIVO": ("0", "bool", "Exigir órdenes con etapa Listo registrada"),
    "REQ_CAJA_TOLERANCIA": ("0.00", "dec", "Diferencia de caja (S/) que se tolera sin justificar"),
    "REQ_LISTO_PCT": ("90", "dec", "% mínimo de órdenes del trabajador con etapa Listo registrada"),
    "REQ_ENTREGAS_ACTIVO": ("0", "bool", "Exigir entregas a tiempo"),
    "REQ_ENTREGAS_PCT": ("75", "dec", "% mínimo de órdenes listas a la hora prometida (POR CONFIRMAR)"),
    # Puntualidad
    "TOLERANCIA_MIN": ("10", "int", "Minutos de tolerancia en la entrada, se descuentan de la tardanza (si el trabajador no tiene una propia)"),
    "PTS_A_TIEMPO": ("1", "dec", "Puntos por entrar a tiempo"),
    "PTS_TARDE_1_5": ("-1", "dec", "Tardanza de 1 a 5 minutos (pasada la tolerancia)"),
    "PTS_TARDE_6_15": ("-3", "dec", "Tardanza de 6 a 15 minutos (pasada la tolerancia)"),
    "PTS_TARDE_MAS_15": ("-5", "dec", "Tardanza de más de 15 minutos pasada la tolerancia (el día no cuenta)"),
    "PTS_FALTA": ("-10", "dec", "Falta injustificada"),
    "PTS_MES_SIN_TARDANZAS": ("5", "dec", "Bonus al cierre por mes completo sin tardanzas ni faltas"),
    # Cola
    "ABANDONO_FACTOR": ("3", "dec", "Una tarea en curso vuelve a la cola si supera N veces sus minutos estándar"),
    "FOTO_PRECIO_MARCA": ("190", "dec", "Precio desde el cual una montura es 'de marca' (sale primero)"),
    "WA_RESP_MINUTOS": ("30", "int", "Minutos para responder a un cliente y ganar puntos"),
    "WA_ENVIOS_MIN_DIA": ("20", "int", "Renovaciones + reactivaciones mínimas al día para dar por enviada la lista"),
    "INV_DIA_INICIO": ("1", "int", "Día del mes en que se abre la toma de inventario (si cae domingo o feriado, pasa al siguiente día). Si no se abrió, la gerencia recibe una alerta"),
    "INV_PLAZO_DIAS": ("2", "int", "Días que dura el conteo de inventario del mes"),
    "MED_MEDIDORES": ("Medidor 1, Medidor 2, Medidor 3", "list",
                      "Medidores de luz que se fotografían cada mes (nombres separados por comas)"),
    "MED_DIA_INICIO": ("24", "int", "Día del mes en que se toman las fotos de los medidores de luz (si cae domingo o feriado, pasa al siguiente día)"),
    "MED_PLAZO_DIAS": ("2", "int", "Días en que la tarea de los medidores sale primero (después sigue en su pantalla hasta hacerla)"),
    "MED_ROL": ("SUPERVISOR", "str", "Rol que toma las fotos de los medidores de luz (ADMIN, SUPERVISOR, VENDEDOR…)"),
    # Fotos de monturas: el trabajador escoge la montura (09/12/2026)
    "FOTO_REEMPLAZO_ANTES": ("2026-12-01", "str", "Las fotos subidas antes de esta fecha (AAAA-MM-DD) se pueden reemplazar por otras mejores"),
    # Revisar monturas (biselador, una vez al mes)
    "REV_DIA_INICIO": ("15", "int", "Día del mes en que el biselador revisa el estado de las monturas (si cae domingo o feriado, pasa al siguiente día)"),
    "REV_PLAZO_DIAS": ("3", "int", "Días en que la revisión de monturas sale primero (después sigue en su pantalla hasta hacerla)"),
    "REV_PROBLEMAS": ("Brazos flojos, Pelada, Rota, Falta tornillo, Plaquetas dañadas, Rayada, Desoldada, Bisagra dañada, Otro",
                      "list", "Problemas que se pueden registrar al revisar monturas"),
    # Limpiar monturas y vitrinas
    "LIMP_DIAS": ("martes, viernes", "list", "Días de la semana en que se limpian monturas y vitrinas"),
    "LIMP_ROLES": ("VENDEDOR, SUPERVISOR", "list", "Roles a los que se asigna la limpieza"),
    "VITRINAS": ("ACETATO HOMBRE, ACETATO MUJER, CAREY HOMBRE, CAREY MUJER, METAL MESA, MONTURAS DE MARCA, "
                 "NANO, NIÑOS, SOLARES, TENDENCIA HOMBRE, TENDENCIA MUJER, TENDENCIA OFERTA, OFERTA, LECTORES, SEGURIDAD",
                 "list", "Vitrinas de la tienda (limpieza e inventario)"),
    # Horas extra
    "EXTRA_VENTA_DESDE": ("19:00", "time", "Horas extra: cuentan si el trabajador vendió desde esta hora…"),
    "EXTRA_VENTA_HASTA": ("20:00", "time", "…hasta esta hora"),
    "EXTRA_ENTREGA_DESDE": ("19:00", "time", "Horas extra: o si hubo una entrega pactada desde esta hora (domingos y feriados: desde 45 min antes del cierre)"),
    "EXTRA_MINIMO_MIN": ("10", "int", "Minutos mínimos después del turno para registrar horas extra"),
    "INV_UNIDAD": ("montura", "str", "Unidad del conteo (POR CONFIRMAR: montura o bandeja)"),
    "TEL_LOTE": ("10", "int", "Clientes por tarea de teléfonos"),
    "TEL_LOTES_ABIERTOS": ("3", "int", "Máximo de lotes de teléfonos abiertos a la vez"),
    # Asistencia
    "IPS_TIENDA": ("", "list", "IPs públicas del local permitidas para marcar (opcional, separadas por coma)"),
    "HORARIO_LS_INICIO": ("09:00", "time", "Lunes a sábado: apertura y entrada del equipo"),
    "HORARIO_LS_FIN": ("19:45", "time", "Lunes a sábado: cierre y salida del equipo"),
    "HORARIO_DF_INICIO": ("10:30", "time", "Domingos y feriados: apertura y entrada"),
    "HORARIO_DF_FIN": ("18:00", "time", "Domingos y feriados: cierre y salida"),
    "FERIADOS": (
        "2026-12-08,2026-12-09,2026-12-25,2027-01-01,2027-03-25,2027-03-26,2027-05-01,2027-06-07,"
        "2027-06-29,2027-07-23,2027-07-28,2027-07-29,2027-08-06,2027-08-30,2027-10-08,2027-11-01,"
        "2027-12-08,2027-12-09,2027-12-25",
        "list", "Feriados nacionales (AAAA-MM-DD, separados por coma); se atiende 10:30 a 18:00",
    ),
    "ACCESO_CONTROL": ("1", "bool", "Los trabajadores solo usan el sistema dentro del horario de atención"),
    "ACCESO_MARGEN_FIN": ("15", "int", "Minutos después del cierre en que aún pueden terminar una venta"),
    # Bono del equipo por venta del mes
    "BONO_T1_VENTA": ("50000", "dec", "Bono de ventas: venta del mes para el tramo 1 (S/)"),
    "BONO_T1_MONTO": ("1000", "dec", "Tramo 1: monto en partes iguales (S/)"),
    "BONO_T2_VENTA": ("55000", "dec", "Tramo 2: venta del mes (S/)"),
    "BONO_T2_ADICIONAL": ("300", "dec", "Tramo 2: adicional repartido por puntos de venta (S/)"),
    "BONO_T3_VENTA": ("65000", "dec", "Tramo 3: venta del mes (S/)"),
    "BONO_T3_ADICIONAL": ("1000", "dec", "Tramo 3: adicional repartido por puntos de venta (S/)"),
    "PV_MONTURA_MARCA": ("3", "dec", "Puntos de venta por montura de marca"),
    "PV_PRECIO_MARCA": ("190", "dec", "Precio desde el cual una montura cuenta como de marca (S/)"),
    "PV_MULTIFOCAL_DIGITAL": ("3", "dec", "Puntos de venta por par multifocal digital"),
    "PV_FOTO": ("1", "dec", "Puntos de venta por luna fotocromática o Foto + Blue"),
    "PV_FOTO_UNIDAD": ("luna", "str", "Fotocromáticas: 'luna' (un par = 2) o 'par' (un par = 1)"),
    "PV_TOPE_PCT": ("100", "dec", "Máximo % del adicional que puede llevarse una persona (100 = sin tope)"),
    # Reglas de la versión 2 (24/11/2026)
    "BISEL_META_POR_ORDEN": ("2", "dec", "Biselador: puntos que baja su meta por cada orden biselada ese día"),
    "VENTA_WA_DIAS": ("20", "int", "Venta por WhatsApp: días máximos entre el chat y la venta"),
    "VENTA_WA_EXCLUIR_DIAS": ("30", "int", "No cuenta si el cliente tenía otro ticket en estos días antes del chat"),
    "VENTA_WA_MONTO_MIN": ("100", "dec", "Venta por WhatsApp: monto mínimo del ticket (S/)"),
    "DEVOLUCIONES_MAX_DIA": ("3", "int", "Devoluciones de tareas permitidas por persona al día"),
    "PTS_TAREA_VENCIDA": ("-4", "dec", "Tarea asignada por la gerencia que vence sin hacerse"),
    "WA_ESPERA_AVISO_MIN": ("2", "int", "Minutos sin respuesta para avisar en la TV que un cliente espera"),
    "WA_ESPERA_REPETIR_MIN": ("10", "int", "Cada cuántos minutos la TV repite el aviso"),
    # Alertas
    "ALERTA_WA_POR_HORA": ("20", "int", "Respuestas de WhatsApp por hora que generan alerta"),
    "ALERTA_FACTOR_PUNTOS": ("3", "dec", "Alerta si los puntos del día superan N veces el promedio"),
    # Dashboard de gerencia
    "DASH_EQUILIBRIO": ("51400", "dec", "Dashboard: punto de equilibrio mensual, venta con IGV (S/)"),
    "DASH_META_MENSUAL": ("60000", "dec", "Dashboard: meta de venta mensual (S/); 2027: 60,000"),
    # Cierre
    "CIERRE_BLOQUEA_PENDIENTES": ("1", "bool", "No cerrar el mes si hay tareas pendientes de revisión"),
    "INICIO_PROGRAMA": ("2026-12-01", "str", "Fecha de inicio de Puntos IC"),
}


def _convertir(valor, tipo):
    if tipo == "dec":
        return Decimal(str(valor).strip() or "0")
    if tipo == "int":
        return int(Decimal(str(valor).strip() or "0"))
    if tipo == "bool":
        return str(valor).strip().lower() in ("1", "si", "sí", "true", "yes")
    if tipo == "list":
        return [v.strip() for v in str(valor).split(",") if v.strip()]
    if tipo == "time":
        h, m = str(valor).strip().split(":")[:2]
        return time(int(h), int(m))
    return str(valor)


def valor_crudo(clave, fecha=None):
    from .models import ParametroIncentivo

    from .tiempo import hoy

    fecha = fecha or hoy()
    fila = (
        ParametroIncentivo.objects.filter(clave=clave, vigente_desde__lte=fecha)
        .order_by("-vigente_desde", "-id")
        .first()
    )
    if fila is not None:
        return fila.valor
    return DEFAULTS[clave][0]


def P(clave, fecha=None):
    """Valor del parámetro ya convertido a su tipo."""
    return _convertir(valor_crudo(clave, fecha), DEFAULTS[clave][1])
