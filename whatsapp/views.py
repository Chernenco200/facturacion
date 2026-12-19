from django.shortcuts import render, redirect, get_object_or_404 

# Create your views here.
import os
import json

from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt

from .models import ConversacionWhatsApp, CitaWhatsApp, MensajeWhatsApp

from .utils import enviar_whatsapp_texto, avisar_asesor, subir_media_whatsapp, enviar_whatsapp_pdf, enviar_whatsapp_texto_y_guardar, nombre_corto_cliente, normalizar_numero, enviar_whatsapp_imagen, descargar_media_whatsapp

from core.models import TicketVenta, OrdenTrabajo, Cliente

from django.contrib.auth.decorators import login_required
from django.db.models import Max

from .ai import responder_con_openai
from .privacidad import numero_para_usuario
from django.views.decorators.http import require_POST

from datetime import timedelta
from django.utils import timezone
import traceback

from django.contrib import messages
from django.core.files.base import ContentFile

VERIFY_TOKEN = os.environ.get("VERIFY_TOKEN")
FACEBOOK_VERIFY_TOKEN = os.environ.get("FACEBOOK_VERIFY_TOKEN", "optica_ic_facebook_2026")


def enviar_menu_principal(numero):
    mensaje = (
        "Hola, soy el asistente virtual de Óptica IC 👓\n\n"
        "¿En qué puedo ayudarte?\n\n"
        "1️⃣ Horario de atención\n"
        "2️⃣ Estado de mi ticket\n"
        "3️⃣ Ubicación\n"
        "4️⃣ Sacar una cita\n"
        "5️⃣ Hablar con un asesor\n\n"
        "0️⃣ Menú principal"
    )
    enviar_whatsapp_texto_y_guardar(numero, mensaje)


# ==============================================================
# Ayudas del bot
# ==============================================================

HUMANO_CADUCA = timedelta(hours=12)
AVISO_FUERA_HORARIO = "Gracias por escribirnos. En este momento la tienda está cerrada."
PEDIDO_CALIFICACION = "Por favor responde con un número del 1 al 5"


def _info_messenger(numero):
    if not str(numero).startswith("fb:"):
        return None
    from .messenger import ventana

    textos = {
        "RESPUESTA": "Conversación de Facebook Messenger: puedes responder normalmente (el cliente escribió hace menos de 24 h).",
        "ASESOR": "Pasaron más de 24 h desde el último mensaje del cliente: solo un asesor puede responder, hasta 7 días después.",
        "CERRADA": "Pasaron más de 7 días: Facebook no permite escribirle hasta que el cliente vuelva a escribir.",
    }
    v = ventana(numero)
    return {"ventana": v, "texto": textos[v]}


def canal_cliente(numero):
    """'WhatsApp: 51987…' o 'Facebook Messenger: Nombre' para los avisos al asesor."""
    if str(numero).startswith("fb:"):
        nombre = (MensajeWhatsApp.objects.filter(numero=numero).exclude(nombre__isnull=True).exclude(nombre="")
                  .values_list("nombre", flat=True).first())
        return f"Facebook Messenger: {nombre or 'sin nombre'}"
    return f"WhatsApp: {numero}"


PIDE_TICKET = ("Claro 😊 Para revisar el estado de tus lentes, por favor escribe el número de tu ticket.\n\n"
               "Lo encuentras en tu mensaje de compra. Ejemplo: 002650")


def _avisar(numero, asunto, texto_cliente, detalle=""):
    try:
        avisar_asesor(f"🔔 {asunto}\n\nCliente {canal_cliente(numero)}\nMensaje recibido: {texto_cliente}\n"
                      + (f"\n{detalle}\n" if detalle else "") + "\nRevisar la bandeja de Óptica IC.")
    except Exception as error:  # noqa: BLE001
        print("ERROR AVISANDO AL ASESOR:", error)


def responder_estado(numero, conversacion, texto_cliente=""):
    """
    Si el celular es de un cliente con pedidos en curso, le responde el estado
    de cada uno sin pedirle el ticket. Si no, le pide el número de ticket.
    """
    from .reglas import pedidos_del_celular, texto_estado_orden

    ordenes = pedidos_del_celular(numero)
    if not ordenes:
        conversacion.estado = "ESPERANDO_TICKET"
        conversacion.save(update_fields=["estado"])
        enviar_whatsapp_texto_y_guardar(numero, PIDE_TICKET)
        return False
    bloques, vencida = [], False
    for orden in ordenes:
        texto, v = texto_estado_orden(orden)
        bloques.append(texto)
        vencida = vencida or v
    enviar_whatsapp_texto_y_guardar(numero, "\n\n".join(bloques) + "\n\nÓptica IC\nInnovación y Calidad")
    if vencida:
        _avisar(numero, "PEDIDO CON ENTREGA VENCIDA: EL CLIENTE PREGUNTA", texto_cliente,
                "Confírmale la nueva hora de entrega.")
        conversacion.modo = "HUMANO"
        conversacion.estado = "ASESOR"
        conversacion.save()
    else:
        conversacion.estado = "FINALIZADO"
        conversacion.save(update_fields=["estado"])
    return True


def responder_documento(numero, conversacion, tipo, documento, texto_cliente):
    """DNI/RUC/CE para la boleta o factura: se agradece, se guarda y se avisa al asesor."""
    from .reglas import respuesta_documento

    guardado = ""
    try:
        n = normalizar_numero(numero)
        nueve = n[2:] if n.startswith("51") else n
        cliente = Cliente.objects.filter(telefono__in=[nueve, n, "+" + n]).first()
        if cliente and not (cliente.DNI or "").strip() and tipo in ("DNI", "CE"):
            cliente.DNI = documento
            cliente.save(update_fields=["DNI"])
            guardado = f" Se guardó en el cliente {cliente.nombre}."
    except Exception as error:  # noqa: BLE001
        print("NO SE GUARDÓ EL DOCUMENTO:", error)
    enviar_whatsapp_texto_y_guardar(numero, respuesta_documento(tipo, documento))
    _avisar(numero, f"CLIENTE ENVÍA SU {tipo} PARA EL COMPROBANTE", texto_cliente,
            f"Envíale su {'factura' if tipo == 'RUC' else 'boleta'} electrónica.{guardado}")
    conversacion.estado = "FINALIZADO"
    conversacion.save(update_fields=["estado"])


def extraer_calificacion(texto):
    """'5', '5️⃣', 'le pongo 4', '⭐⭐⭐⭐' -> '5'/'4'; None si no hay una sola nota del 1 al 5."""
    import re as _re
    t = (texto or "").replace("\ufe0f", "").replace("\u20e3", "")
    estrellas = t.count("⭐") + t.count("🌟")
    if 1 <= estrellas <= 5 and not _re.search(r"\d", t):
        return str(estrellas)
    numeros = _re.findall(r"(?<!\d)([1-5])(?!\d)", t)
    if len(set(numeros)) == 1 and len(t) <= 60:
        return numeros[0]
    return None


def contiene_palabra(texto, palabras):
    """Busca palabras o frases completas ('mal' no coincide con 'normal')."""
    import re as _re
    return any(_re.search(r"(?<!\w)" + _re.escape(p) + r"(?!\w)", texto) for p in palabras)


def tienda_abierta(ahora=None):
    """(abierta, texto de la próxima apertura). Usa el horario de Puntos IC si está instalado."""
    try:
        from incentivos.horario import tienda_abierta as _abierta
        return _abierta(ahora)
    except Exception:
        return True, "en breve"


def responder_mensaje(numero, texto):

    numero = normalizar_numero(numero)
    texto_original = (texto or "").strip()
    texto = texto_original.lower()

    if not texto_original:
        print("Mensaje vacío. No se procesa.")
        return

    # ==========================================================
    # 1. OBTENER O CREAR CONVERSACIÓN
    # ==========================================================

    conversacion, created = ConversacionWhatsApp.objects.get_or_create(
        numero=numero,
        defaults={
            "modo": "BOT",
            "estado": "INICIO",
        }
    )

    # Respuestas automáticas de otros negocios: no se contestan.
    from . import reglas

    if reglas.es_autorespuesta_externa(texto_original):
        print("AUTORRESPUESTA DE OTRO NEGOCIO: no se responde.", numero)
        return

    # ==========================================================
    # 2. FUNCIÓN INTERNA PARA AVISAR AL ASESOR
    # ==========================================================

    def notificar_asesor(asunto, detalle=None):

        mensaje_aviso = (
            f"🔔 {asunto}\n\n"
            f"Cliente {canal_cliente(numero)}\n"
            f"Mensaje recibido: {texto_original}\n"
        )

        if detalle:
            mensaje_aviso += f"\n{detalle}\n"

        mensaje_aviso += "\nRevisar la bandeja de Óptica IC."

        try:
            resultado = avisar_asesor(mensaje_aviso)

            print("=== AVISO AL ASESOR ===")
            print("CLIENTE:", numero)
            print("MOTIVO:", asunto)
            print("RESULTADO:", resultado)

            if not resultado:
                print(
                    "ADVERTENCIA: No se confirmó el envío "
                    "de la notificación al asesor."
                )

            return bool(resultado)

        except Exception as error:
            print("ERROR AVISANDO AL ASESOR:", str(error))
            return False

    # ==========================================================
    # 3. FUNCIÓN INTERNA PARA TRANSFERIR A HUMANO
    # ==========================================================

    def pasar_a_humano(asunto, detalle=None, mensaje_cliente=None):

        notificar_asesor(asunto, detalle)

        conversacion.modo = "HUMANO"
        conversacion.estado = "ASESOR"
        conversacion.save()

        if mensaje_cliente:
            enviar_whatsapp_texto_y_guardar(
                numero,
                mensaje_cliente
            )

        return

    # ==========================================================
    # 4. CONTROL DE INACTIVIDAD
    # ==========================================================
    # Cada estado de espera caduca a su tiempo. Antes la encuesta caducaba
    # a los 30 minutos y una calificación enviada más tarde ("5") se tomaba
    # como opción del menú; y el seguimiento de lentes no caducaba nunca.

    CADUCIDAD_ESTADOS = {
        "ESPERANDO_TICKET": timedelta(minutes=30),
        "ESPERANDO_CONFIRMACION_ASESOR": timedelta(minutes=30),
        "ESPERANDO_DATOS_CITA": timedelta(hours=2),
        "ESPERANDO_ENCUESTA": timedelta(hours=72),
        "ESPERANDO_CONFIRMACION_SEGUIMIENTO": timedelta(hours=72),
    }

    if not created:

        desde = conversacion.estado_desde or conversacion.actualizado
        tiempo_en_estado = timezone.now() - desde

        caducidad = CADUCIDAD_ESTADOS.get(conversacion.estado)

        if (
            conversacion.modo == "BOT"
            and caducidad
            and tiempo_en_estado > caducidad
        ):

            conversacion.estado = "INICIO"
            conversacion.save(update_fields=["estado"])

            print(
                f"Estado pendiente vencido para {numero}. "
                "Se procesará el mensaje actual normalmente."
            )

        # Atención humana sin respuesta del equipo por mucho tiempo:
        # el bot vuelve a atender para que el cliente no quede sin respuesta.
        if conversacion.modo == "HUMANO":
            ultima_humana = (
                MensajeWhatsApp.objects.filter(numero=numero, tipo="SALIENTE")
                .order_by("-creado").values_list("creado", flat=True).first()
            )
            referencia = max(filter(None, [ultima_humana, desde]))
            if timezone.now() - referencia > HUMANO_CADUCA:
                conversacion.modo = "BOT"
                conversacion.estado = "INICIO"
                conversacion.save()
                print(f"Atención humana vencida para {numero}: vuelve el bot.")

    # ==========================================================
    # 5. REINICIAR CONVERSACIÓN FINALIZADA
    # ==========================================================

    if conversacion.estado == "FINALIZADO":

        conversacion.modo = "BOT"
        conversacion.estado = "INICIO"
        conversacion.save()

    # ==========================================================
    # 6. VOLVER AL BOT / MENÚ PRINCIPAL
    # ==========================================================

    if texto in [
        "0",
        "0️⃣",
        "menu",
        "menú",
        "menu principal",
        "menú principal",
    ]:

        conversacion.modo = "BOT"
        conversacion.estado = "INICIO"
        conversacion.save()

        enviar_menu_principal(numero)
        return

    # ==========================================================
    # 7. CONVERSACIÓN EN MODO HUMANO
    # ==========================================================

    if conversacion.modo == "HUMANO":

        print(
            f"Cliente {numero} está en modo HUMANO. "
            "Se notificará al asesor."
        )

        notificar_asesor(
            "NUEVO MENSAJE EN ATENCIÓN HUMANA",
            "El cliente está siendo atendido por un asesor."
        )

        # Fuera del horario de atención, avisar al cliente una sola vez
        # cuándo le responderemos (para que no quede sin respuesta).
        abierta, proxima = tienda_abierta()
        if not abierta:
            ya_avisado = MensajeWhatsApp.objects.filter(
                numero=numero,
                mensaje__startswith=AVISO_FUERA_HORARIO,
                creado__gte=timezone.now() - timedelta(hours=10),
            ).exists()
            if not ya_avisado:
                enviar_whatsapp_texto_y_guardar(
                    numero,
                    f"{AVISO_FUERA_HORARIO} Te responderemos {proxima}. 😊"
                )

        return

    # ==========================================================
    # 8. CONFIRMACIÓN DE ASESOR PENDIENTE
    # ==========================================================

    if conversacion.estado == "ESPERANDO_CONFIRMACION_ASESOR":

        if texto in [
            "1", "1️⃣", "si", "sí", "sip",
            "ok", "dale", "quiero", "asesor",
        ]:

            pasar_a_humano(
                "CLIENTE CONFIRMA ATENCIÓN HUMANA",
                mensaje_cliente=(
                    "Perfecto 😊\n\n"
                    "Tu solicitud ha sido derivada a nuestro equipo. "
                    "Un asesor de Óptica IC continuará la atención "
                    "en breve.\n\n"
                    "Para volver al menú principal escribe 0️⃣"
                )
            )
            return

        conversacion.estado = "FINALIZADO"
        conversacion.save(update_fields=["estado"])

        enviar_whatsapp_texto_y_guardar(
            numero,
            "Entendido 😊 Si más adelante necesitas ayuda, "
            "aquí estaremos."
        )
        return

    # ==========================================================
    # 9. CONFIRMACIÓN DE SEGUIMIENTO DE LENTES
    # ==========================================================

    if conversacion.estado == "ESPERANDO_CONFIRMACION_SEGUIMIENTO":

        texto_confirmacion = texto.replace("\ufe0f", "").strip()

        RESPUESTAS_POSITIVAS = [
            "👍",
            "👍🏻",
            "👍🏼",
            "👍🏽",
            "👍🏾",
            "👍🏿",
            "👌",
            "✅",
            "si",
            "sí",
            "sip",
            "todo bien",
            "todo esta bien",
            "todo está bien",
            "muy bien",
            "excelente",
            "perfecto",
            "bien",
            "ok",
            "gracias",
        ]

        if (
            texto in RESPUESTAS_POSITIVAS
            or texto_confirmacion in RESPUESTAS_POSITIVAS
        ):

            conversacion.estado = "FINALIZADO"
            conversacion.save(update_fields=["estado"])

            enviar_whatsapp_texto_y_guardar(
                numero,
                "¡Muchas gracias por confirmarnos! 😊\n\n"
                "Nos alegra saber que todo va bien con tus lentes.\n\n"
                "¡Gracias por confiar en Óptica IC!"
            )
            return

        PALABRAS_PROBLEMA = [
            "problema",
            "molestia",
            "incomodo",
            "incómodo",
            "mareo",
            "borroso",
            "no veo",
            "mal",
            "reclamo",
            "no estoy bien",
        ]

        if contiene_palabra(texto, PALABRAS_PROBLEMA):

            pasar_a_humano(
                "CLIENTE REPORTA PROBLEMA CON SUS LENTES",
                mensaje_cliente=(
                    "Gracias por contarnos lo ocurrido. 😊\n\n"
                    "Hemos recibido tu mensaje y un asesor "
                    "de Óptica IC continuará la atención.\n\n"
                    "Para volver al menú principal escribe 0️⃣"
                )
            )
            return

        # Respuesta distinta: continuar con el procesamiento
        # normal y permitir que OpenAI analice el historial.
        conversacion.estado = "INICIO"
        conversacion.save(update_fields=["estado"])

    # ==========================================================
    # 10. ENCUESTA DE CALIFICACIÓN DEL 1 AL 5
    # ==========================================================

    if conversacion.estado == "ESPERANDO_ENCUESTA":

        calificacion = extraer_calificacion(texto_original)

        if calificacion:

            conversacion.estado = "FINALIZADO"
            conversacion.save(update_fields=["estado"])

            enviar_whatsapp_texto_y_guardar(
                numero,
                "¡Gracias por calificar tu experiencia "
                "con Óptica IC! 🙌\n\n"
                f"Tu respuesta fue: {calificacion}/5\n\n"
                "Tu opinión nos ayuda a mejorar."
            )
            return

        # Si ya se le pidió el número una vez, no insistir: se atiende el
        # mensaje con normalidad (la IA ve en el historial que hubo encuesta).
        ultimo_saliente = (
            MensajeWhatsApp.objects.filter(numero=numero).exclude(tipo="ENTRANTE")
            .order_by("-creado", "-pk").values_list("mensaje", flat=True).first()
        ) or ""
        respuesta_corta = len(texto_original) <= 25 and texto not in [
            "hola", "hi", "buenos dias", "buenos días", "buenas tardes", "buenas noches",
        ]
        if respuesta_corta and not ultimo_saliente.startswith(PEDIDO_CALIFICACION):
            enviar_whatsapp_texto_y_guardar(
                numero,
                f"{PEDIDO_CALIFICACION} 😊"
            )
            return

        conversacion.estado = "INICIO"
        conversacion.save(update_fields=["estado"])

    # ==========================================================
    # 11. RECEPCIÓN DE DATOS PARA CITA
    # ==========================================================

    if conversacion.estado == "ESPERANDO_DATOS_CITA" and not reglas.parecen_datos_de_cita(texto_original):
        # Es otra pregunta (p. ej. un precio): se atiende normalmente.
        conversacion.estado = "INICIO"
        conversacion.save(update_fields=["estado"])

    if conversacion.estado == "ESPERANDO_DATOS_CITA":

        CitaWhatsApp.objects.create(
            numero=numero,
            datos_cliente=texto_original
        )

        pasar_a_humano(
            "NUEVA SOLICITUD DE CITA",
            mensaje_cliente=(
                "Gracias 😊 Hemos recibido tus datos para la cita.\n\n"
                "Un asesor de Óptica IC te confirmará "
                "la disponibilidad en breve.\n\n"
                "Para volver al menú principal escribe 0️⃣"
            )
        )
        return

    # ==========================================================
    # 12. CLIENTE ESTABA CONSULTANDO SU TICKET
    # ==========================================================

    documento = reglas.documento_identidad(texto_original)
    if documento and conversacion.estado in ("INICIO", "FINALIZADO", "ESPERANDO_TICKET"):
        responder_documento(numero, conversacion, documento[0], documento[1], texto_original)
        return

    if conversacion.estado == "ESPERANDO_TICKET":

        encontrado = consultar_estado_ticket(
            numero,
            texto_original
        )
        conversacion.refresh_from_db()
        if conversacion.modo == "HUMANO":
            return

        conversacion.estado = (
            "FINALIZADO" if encontrado else "ESPERANDO_TICKET"
        )
        conversacion.save(update_fields=["estado"])
        return

    # ==========================================================
    # 13. SALUDO / MENÚ
    # ==========================================================

    if texto in [
        "hola",
        "hi",
        "buenos dias",
        "buenos días",
        "buenas tardes",
        "buenas noches",
    ]:

        conversacion.estado = "INICIO"
        conversacion.save(update_fields=["estado"])

        enviar_menu_principal(numero)
        return

    # ==========================================================
    # 14. ACUSES ("gracias", "👍", "ok"): según lo último que se le envió
    # ==========================================================

    if reglas.es_acuse(texto_original):
        ultimo = reglas.ultimo_saliente(numero, [numero, numero[2:] if numero.startswith("51") else numero])
        tipo = None
        if ultimo and timezone.now() - ultimo.creado < timedelta(days=7):
            tipo = reglas.tipo_de_mensaje(ultimo.mensaje)
        if tipo == "CORTESIA" and timezone.now() - ultimo.creado < timedelta(hours=12):
            print("Acuse a una cortesía: no se responde para no alargar la conversación.")
            return
        if tipo in ("COMPRA", "LISTO", "ENCUESTA", "REACTIVACION", "CONTROL") or not reglas.es_solo_afirmacion(texto_original):
            conversacion.estado = "FINALIZADO"
            conversacion.save(update_fields=["estado"])
            enviar_whatsapp_texto_y_guardar(numero, reglas.respuesta_a_acuse(tipo, reglas.horario_hoy()))
            return
        # "sí" / "ok" a otra cosa: lo interpreta la IA con el historial.

    # ==========================================================
    # 14.1 NÚMERO DE TICKET SUELTO ("002637")
    # ==========================================================

    n_ticket = reglas.numero_ticket_suelto(texto_original)
    if n_ticket:
        encontrado = consultar_estado_ticket(numero, str(n_ticket))
        conversacion.refresh_from_db()
        if conversacion.modo == "HUMANO":
            return
        conversacion.estado = "FINALIZADO" if encontrado else "ESPERANDO_TICKET"
        conversacion.save(update_fields=["estado"])
        return

    # ==========================================================
    # 15. HORARIO
    # ==========================================================

    if texto in ["1", "1️⃣"] or reglas.pregunta_horario(texto_original):

        conversacion.estado = "FINALIZADO"
        conversacion.save(update_fields=["estado"])

        enviar_whatsapp_texto_y_guardar(numero, reglas.mensaje_horario())
        return

    # ==========================================================
    # 16. CONSULTA DIRECTA DE TICKET
    # ==========================================================

    if texto.startswith("ticket"):

        partes = texto_original.split(maxsplit=1)

        if len(partes) > 1 and partes[1].strip():

            encontrado = consultar_estado_ticket(
                numero,
                partes[1].strip()
            )
            conversacion.refresh_from_db()
            if conversacion.modo == "HUMANO":
                return

            conversacion.estado = (
                "FINALIZADO" if encontrado else "ESPERANDO_TICKET"
            )
            conversacion.save(update_fields=["estado"])
            return

        conversacion.estado = "ESPERANDO_TICKET"
        conversacion.save(update_fields=["estado"])

        enviar_whatsapp_texto_y_guardar(
            numero,
            "Por favor escribe el número de tu ticket.\n\n"
            "Ejemplo: 002650"
        )
        return

    # ==========================================================
    # 17. ESTADO DE TICKET
    # ==========================================================

    if (
        texto in ["2", "2️⃣"]
        or "estado" in texto
        or "ticket" in texto
    ):

        responder_estado(numero, conversacion, texto_original)
        return

    # ==========================================================
    # 18. UBICACIÓN
    # ==========================================================

    if (
        texto in ["3", "3️⃣"]
        or "ubicacion" in texto
        or "ubicación" in texto
        or "direccion" in texto
        or "dirección" in texto
    ):

        conversacion.estado = "FINALIZADO"
        conversacion.save(update_fields=["estado"])

        enviar_whatsapp_texto_y_guardar(
            numero,
            "Estamos ubicados en:\n"
            "Jr. Camaná 560 - Cercado de Lima.\n\n"
            "Referencia: Entre Av. Emancipación "
            "y Jr. Huancavelica."
        )
        return

    # ==========================================================
    # 19. SACAR CITA
    # ==========================================================

    if texto in ["4", "4️⃣"] or ("cita" in texto and not reglas.pregunta_horario(texto_original)):

        conversacion.estado = "ESPERANDO_DATOS_CITA"
        conversacion.save(update_fields=["estado"])

        enviar_whatsapp_texto_y_guardar(
            numero,
            "Claro 😊 Para separar una cita, "
            "envíanos en un solo mensaje:\n\n"
            "1. Nombre completo\n"
            "2. Día deseado\n"
            "3. Hora aproximada\n"
            "4. Motivo de consulta\n\n"
            "Ejemplo:\n"
            "Juan Pérez, martes 5:00 p.m., medida de vista"
        )
        return

    # ==========================================================
    # 20. ASESOR DIRECTO DESDE EL MENÚ
    # ==========================================================

    if (
        texto in ["5", "5️⃣"]
        or "asesor" in texto
        or "persona" in texto
    ):

        pasar_a_humano(
            "CLIENTE SOLICITA ASESOR",
            mensaje_cliente=(
                "Un asesor de Óptica IC te atenderá en breve.\n\n"
                "Para volver al menú principal escribe 0️⃣"
            )
        )
        return

    # ==========================================================
    # 21. SOLICITUD DE RENOVACIÓN DE LENTES
    # ==========================================================

    PALABRAS_RENOVACION = [
        "renovar mis lentes",
        "renovación de mis lentes",
        "renovacion de mis lentes",
        "renovar lentes",
        "renovar los lentes",
        "mis mismas medidas",
        "mismas medidas",
        "medidas anteriores",
        "mis medidas anteriores",
        "hacerme otros lentes",
        "comprar otros lentes",
    ]

    if any(frase in texto for frase in PALABRAS_RENOVACION):

        pasar_a_humano(
            "CLIENTE SOLICITA RENOVACIÓN DE LENTES",
            mensaje_cliente=(
                "¡Claro! 😊 Podemos ayudarte con la "
                "renovación de tus lentes.\n\n"
                "Un asesor de Óptica IC revisará tu solicitud "
                "y continuará la atención.\n\n"
                "Para volver al menú principal escribe 0️⃣"
            )
        )
        return

    # ==========================================================
    # 22. CONSULTAR OPENAI UNA SOLA VEZ
    # ==========================================================

    print("USANDO OPENAI PARA:", texto_original)

    try:

        respuesta_ia = responder_con_openai(
            numero,
            texto_original
        )

        respuesta_ia = (respuesta_ia or "").strip()

        if not respuesta_ia:
            raise ValueError("OpenAI devolvió una respuesta vacía.")

    except Exception as error:

        print("ERROR OPENAI:", str(error))

        # Avisar al asesor sin responder al cliente
        notificar_asesor(
            "ERROR AL PROCESAR CONSULTA CON OPENAI",
            detalle=(
                f"Error técnico: {str(error)}\n"
                "El cliente requiere atención humana."
            )
        )

        # Activar atención humana y avisar al cliente (antes quedaba sin respuesta)
        conversacion.modo = "HUMANO"
        conversacion.estado = "ASESOR"
        conversacion.save()

        abierta, proxima = tienda_abierta()
        enviar_whatsapp_texto_y_guardar(
            numero,
            "Gracias por escribirnos 😊 Un asesor de Óptica IC te responderá "
            + ("en breve." if abierta else f"{proxima}.")
        )
        return

    print("RESPUESTA OPENAI:", respuesta_ia)

    respuesta_mayuscula = respuesta_ia.upper()

    # ==========================================================
    # 23. INTENCIÓN: ESTADO DE TICKET
    # ==========================================================

    if "[INTENCION:ESTADO_TICKET]" in respuesta_mayuscula:

        responder_estado(numero, conversacion, texto_original)
        return

    # ==========================================================
    # 24. INTENCIÓN: HORARIO
    # ==========================================================

    if "[INTENCION:HORARIO]" in respuesta_mayuscula:

        conversacion.estado = "FINALIZADO"
        conversacion.save(update_fields=["estado"])

        enviar_whatsapp_texto_y_guardar(numero, reglas.mensaje_horario())
        return

    # ==========================================================
    # 25. INTENCIÓN: UBICACIÓN
    # ==========================================================

    if "[INTENCION:UBICACION]" in respuesta_mayuscula:

        conversacion.estado = "FINALIZADO"
        conversacion.save(update_fields=["estado"])

        enviar_whatsapp_texto_y_guardar(
            numero,
            "Estamos ubicados en Jr. Camaná 560, "
            "Cercado de Lima.\n\n"
            "Referencia: Entre Av. Emancipación "
            "y Jr. Huancavelica."
        )
        return

    # ==========================================================
    # 26. INTENCIÓN: CITA
    # ==========================================================

    if "[INTENCION:CITA]" in respuesta_mayuscula:

        conversacion.estado = "ESPERANDO_DATOS_CITA"
        conversacion.save(update_fields=["estado"])

        enviar_whatsapp_texto_y_guardar(
            numero,
            "Claro 😊 Para separar una cita, envíanos:\n\n"
            "1. Nombre completo\n"
            "2. Día deseado\n"
            "3. Hora aproximada\n"
            "4. Motivo de consulta\n\n"
            "Ejemplo: Juan Pérez, martes 5:00 p.m., "
            "medida de vista."
        )
        return

    # ==========================================================
    # 27. OPENAI NO PUEDE RESPONDER / REQUIERE ASESOR
    # ==========================================================

    if (
        "[INTENCION:ASESOR]" in respuesta_mayuscula
        or "[ASESOR]" in respuesta_mayuscula
    ):

        print("OPENAI SOLICITA INTERVENCIÓN HUMANA:", numero)

        # Notificar al celular del asesor
        notificar_asesor(
            "CLIENTE REQUIERE ATENCIÓN HUMANA",
            detalle=(
                "OpenAI no pudo resolver la consulta "
                "o identificó que necesita intervención humana."
            )
        )

        # Cambiar a modo HUMANO
        conversacion.modo = "HUMANO"
        conversacion.estado = "ASESOR"
        conversacion.save()

        # No responder nada al cliente
        return

    # ==========================================================
    # 28. RESPUESTA NORMAL DE OPENAI
    # ==========================================================

    conversacion.estado = "FINALIZADO"
    conversacion.save(update_fields=["estado"])

    enviar_whatsapp_texto_y_guardar(
        numero,
        respuesta_ia
    )

    return

    

@csrf_exempt
def whatsapp_webhook(request):

    # ==========================================================
    # 1. VERIFICACIÓN DEL WEBHOOK DE META
    # ==========================================================

    if request.method == "GET":

        mode = request.GET.get("hub.mode")
        token = request.GET.get("hub.verify_token")
        challenge = request.GET.get("hub.challenge")

        if mode == "subscribe" and token == VERIFY_TOKEN:
            return HttpResponse(challenge)

        return HttpResponse(
            "Token inválido",
            status=403
        )

    # ==========================================================
    # 2. RECEPCIÓN DE EVENTOS DE WHATSAPP
    # ==========================================================

    if request.method == "POST":

        try:

            data = json.loads(
                request.body.decode("utf-8")
            )

            print("===================================")
            print("WHATSAPP RECIBIDO")
            print(data)
            print("===================================")

            # ==================================================
            # RECORRER TODAS LAS ENTRADAS Y CAMBIOS
            # ==================================================

            for entry in data.get("entry", []):

                for change in entry.get("changes", []):

                    value = change.get("value", {})

                    # ==========================================
                    # 3. ACTUALIZAR ESTADOS DE MENSAJES SALIENTES
                    # ==========================================

                    statuses = value.get("statuses", [])

                    mapa_estados = {
                        "sent": "ENVIADO",
                        "delivered": "ENTREGADO",
                        "read": "LEIDO",
                        "failed": "FALLIDO",
                    }

                    # Jerarquía de estados exitosos.
                    # Evita que una notificación retrasada
                    # haga retroceder el estado del mensaje.

                    prioridad_estados = {
                        "PENDIENTE": 0,
                        "ENVIADO": 1,
                        "ENTREGADO": 2,
                        "LEIDO": 3,
                    }

                    for status_data in statuses:

                        wa_message_id = status_data.get("id")
                        status_meta = status_data.get("status")

                        nuevo_estado = mapa_estados.get(
                            status_meta
                        )

                        print("-----------------------------------")
                        print("ESTADO WHATSAPP RECIBIDO")
                        print("WA_MESSAGE_ID:", wa_message_id)
                        print("STATUS META:", status_meta)
                        print("-----------------------------------")

                        if not wa_message_id or not nuevo_estado:
                            continue

                        # --------------------------------------
                        # TRATAMIENTO DE ESTADO FALLIDO
                        # --------------------------------------

                        if nuevo_estado == "FALLIDO":

                            # No sustituimos un estado de entrega
                            # o lectura ya confirmado por FALLIDO.

                            actualizados = (
                                MensajeWhatsApp.objects
                                .filter(
                                    wa_message_id=wa_message_id,
                                    tipo="SALIENTE",
                                    estado__in=[
                                        "PENDIENTE",
                                        "ENVIADO",
                                    ],
                                )
                                .update(
                                    estado="FALLIDO",
                                )
                            )

                            if actualizados:

                                print(
                                    "ESTADO ACTUALIZADO:",
                                    wa_message_id,
                                    "-> FALLIDO"
                                )

                            else:

                                print(
                                    "ESTADO FALLIDO NO APLICADO:",
                                    wa_message_id
                                )

                            errores = status_data.get(
                                "errors",
                                []
                            )

                            if errores:
                                print(
                                    "DETALLE ERROR META:",
                                    errores
                                )

                            continue

                        # --------------------------------------
                        # ACTUALIZAR SOLO SI EL ESTADO AVANZA
                        # --------------------------------------

                        prioridad_nueva = (
                            prioridad_estados[nuevo_estado]
                        )

                        estados_anteriores = [
                            estado
                            for estado, prioridad
                            in prioridad_estados.items()
                            if prioridad < prioridad_nueva
                        ]

                        actualizados = (
                            MensajeWhatsApp.objects
                            .filter(
                                wa_message_id=wa_message_id,
                                tipo="SALIENTE",
                                estado__in=estados_anteriores,
                            )
                            .update(
                                estado=nuevo_estado,
                                leido=(
                                    nuevo_estado == "LEIDO"
                                ),
                            )
                        )

                        if actualizados:

                            print(
                                "ESTADO ACTUALIZADO:",
                                wa_message_id,
                                "->",
                                nuevo_estado,
                            )

                        else:

                            mensaje_actual = (
                                MensajeWhatsApp.objects
                                .filter(
                                    wa_message_id=wa_message_id,
                                    tipo="SALIENTE",
                                )
                                .first()
                            )

                            if mensaje_actual:

                                print(
                                    "ESTADO CONSERVADO:",
                                    wa_message_id,
                                    "ACTUAL:",
                                    mensaje_actual.estado,
                                    "RECIBIDO:",
                                    nuevo_estado,
                                )

                            else:

                                print(
                                    "NO SE ENCONTRÓ MENSAJE "
                                    "SALIENTE:",
                                    wa_message_id,
                                )

                    # ==========================================
                    # 4. PROCESAR MENSAJES ENTRANTES
                    # ==========================================

                    messages = value.get("messages", [])
                    contacts = value.get("contacts", [])

                    nombres_contactos = {}

                    for contacto in contacts:

                        numero_contacto = contacto.get(
                            "wa_id"
                        )

                        nombre_contacto = (
                            contacto
                            .get("profile", {})
                            .get("name", "")
                        )

                        if numero_contacto:

                            nombres_contactos[
                                numero_contacto
                            ] = nombre_contacto

                    # ==========================================
                    # RECORRER TODOS LOS MENSAJES
                    # ==========================================

                    for message in messages:

                        numero_original = message.get(
                            "from",
                            ""
                        )

                        if not numero_original:

                            print(
                                "MENSAJE SIN NÚMERO. "
                                "SE IGNORA."
                            )

                            continue

                        numero = normalizar_numero(
                            numero_original
                        )

                        if not numero:

                            print(
                                "NÚMERO INVÁLIDO:",
                                numero_original
                            )

                            continue

                        tipo = message.get("type")

                        message_id = message.get("id")

                        nombre_contacto = (
                            nombres_contactos.get(
                                numero_original,
                                ""
                            )
                        )

                        # --------------------------------------
                        # EVITAR MENSAJES DUPLICADOS
                        # --------------------------------------

                        if message_id:

                            ya_registrado = (
                                MensajeWhatsApp.objects
                                .filter(
                                    wa_message_id=message_id,
                                    tipo="ENTRANTE",
                                )
                                .exists()
                            )

                            if ya_registrado:

                                print(
                                    "MENSAJE DUPLICADO IGNORADO:",
                                    message_id
                                )

                                continue

                        # --------------------------------------
                        # OBTENER CONVERSACIÓN
                        # --------------------------------------

                        conversacion, created = (
                            ConversacionWhatsApp.objects
                            .get_or_create(
                                numero=numero,
                                defaults={
                                    "modo": "BOT",
                                    "estado": "INICIO",
                                },
                            )
                        )

                        # ======================================
                        # 5. MENSAJE DE TEXTO
                        # ======================================

                        if tipo == "text":

                            texto = (
                                message
                                .get("text", {})
                                .get("body", "")
                            )

                            MensajeWhatsApp.objects.create(
                                numero=numero,
                                nombre=nombre_contacto,
                                tipo="ENTRANTE",
                                mensaje=texto,
                                wa_message_id=message_id,
                            )

                            print(
                                "MENSAJE ENTRANTE GUARDADO:",
                                message_id
                            )

                            # responder_mensaje() decide: si la conversación
                            # está en modo HUMANO no responde (solo avisa), salvo
                            # que la atención humana haya caducado o sea fuera
                            # del horario de atención.
                            responder_mensaje(
                                numero,
                                texto
                            )

                        # ======================================
                        # 6. MENSAJE DE IMAGEN
                        # ======================================

                        elif tipo == "image":

                            datos_imagen = message.get(
                                "image",
                                {}
                            )

                            media_id = datos_imagen.get(
                                "id"
                            )

                            caption = datos_imagen.get(
                                "caption",
                                ""
                            )

                            mime_type = datos_imagen.get(
                                "mime_type",
                                "image/jpeg"
                            )

                            media_descargado = None

                            if media_id:

                                media_descargado = (
                                    descargar_media_whatsapp(
                                        media_id
                                    )
                                )

                            # ----------------------------------
                            # IMAGEN DESCARGADA CORRECTAMENTE
                            # ----------------------------------

                            if media_descargado:

                                if mime_type == "image/png":
                                    extension = ".png"

                                elif mime_type == "image/webp":
                                    extension = ".webp"

                                else:
                                    extension = ".jpg"

                                nombre_archivo = (
                                    f"imagen_{message_id}"
                                    f"{extension}"
                                )

                                mensaje_imagen = (
                                    MensajeWhatsApp(
                                        numero=numero,
                                        nombre=nombre_contacto,
                                        tipo="ENTRANTE",
                                        mensaje=(
                                            caption
                                            if caption
                                            else "Imagen recibida"
                                        ),
                                        wa_message_id=message_id,
                                    )
                                )

                                mensaje_imagen.archivo.save(
                                    nombre_archivo,
                                    ContentFile(
                                        media_descargado[
                                            "contenido"
                                        ]
                                    ),
                                    save=False,
                                )

                                mensaje_imagen.save()

                                print(
                                    "IMAGEN RECIBIDA Y GUARDADA:",
                                    nombre_archivo
                                )

                            # ----------------------------------
                            # ERROR DESCARGANDO IMAGEN
                            # ----------------------------------

                            else:

                                MensajeWhatsApp.objects.create(
                                    numero=numero,
                                    nombre=nombre_contacto,
                                    tipo="ENTRANTE",
                                    mensaje=(
                                        "Se recibió una imagen, "
                                        "pero no se pudo descargar."
                                    ),
                                    wa_message_id=message_id,
                                )

                                print(
                                    "NO SE PUDO DESCARGAR "
                                    "LA IMAGEN:",
                                    message_id
                                )

        except Exception as e:

            print(
                "ERROR WEBHOOK:",
                repr(e)
            )

        return JsonResponse({
            "status": "ok"
        })

    return HttpResponse(
        "Método no permitido",
        status=405
    )



@csrf_exempt
def webhook_facebook(request):

    # ==========================================
    # VERIFICACIÓN DEL WEBHOOK POR META
    # ==========================================
    if request.method == "GET":

        mode = request.GET.get("hub.mode")
        token = request.GET.get("hub.verify_token")
        challenge = request.GET.get("hub.challenge")

        if mode == "subscribe" and token == FACEBOOK_VERIFY_TOKEN:
            print("FACEBOOK WEBHOOK VERIFICADO")
            return HttpResponse(challenge, status=200)

        print("ERROR VERIFICANDO FACEBOOK WEBHOOK")
        return HttpResponse("Token de verificación incorrecto", status=403)

    # ==========================================
    # MENSAJES ENTRANTES DE MESSENGER (13/12/2026)
    # Pasan por el mismo bot que WhatsApp.
    # ==========================================
    if request.method == "POST":
        from .messenger import firma_valida, procesar_webhook

        # Instagram usa la misma dirección que Messenger (19/12/2026)
        from . import instagram

        if instagram.es_webhook_instagram(request.body):
            return instagram.atender_webhook(request, responder_mensaje)

        if not firma_valida(request.body, request.headers.get("X-Hub-Signature-256", "")):
            print("FACEBOOK: firma inválida, se ignora")
            return HttpResponse(status=403)
        try:
            n = procesar_webhook(request.body, responder_mensaje)
            print("WEBHOOK FACEBOOK: eventos procesados", n)
        except Exception as error:  # noqa: BLE001
            print("ERROR WEBHOOK FACEBOOK:", error)
            traceback.print_exc()
        # Siempre 200: si no, Meta reintenta y al final desactiva el webhook.
        return HttpResponse("EVENT_RECEIVED", status=200)

    return HttpResponse(status=405)



def consultar_estado_ticket(numero, texto_ticket):
    from .reglas import texto_estado_orden

    numero_ticket = texto_ticket.strip().upper()
    numero_ticket = numero_ticket.replace("TICKET", "").replace("N°", "").replace("#", "").strip()
    numero_ticket = numero_ticket.lstrip("0")

    if not numero_ticket or numero_ticket == "123":
        enviar_whatsapp_texto_y_guardar(
            numero,
            "Por favor escribe el número de tu ticket (lo encuentras en tu mensaje de compra).\n\n"
            "Ejemplo: 002650"
        )
        return False

    if not numero_ticket.isdigit():
        enviar_whatsapp_texto_y_guardar(
            numero,
            "No encontramos ese número de ticket.\n\n"
            "Verifica el número e intenta nuevamente.\n\n"
            "Ejemplo: 002650"
        )
        return False

    ticket = TicketVenta.objects.filter(numero=int(numero_ticket)).first()
    if not ticket:
        enviar_whatsapp_texto_y_guardar(
            numero,
            "No encontramos ese número de ticket.\n\n"
            "Verifica el número e intenta nuevamente.\n\n"
            "Ejemplo: 002650"
        )
        return False

    orden = OrdenTrabajo.objects.filter(ticket=ticket).last()

    if not orden:
        enviar_whatsapp_texto_y_guardar(
            numero,
            f"Encontramos tu ticket N° {ticket.numero}, pero aún no tiene orden de trabajo registrada."
        )
        return True

    texto, vencida = texto_estado_orden(orden)
    if orden.estado == "ENTREGADO":
        texto += "\nEste pedido ya fue entregado. Gracias por confiar en Óptica IC 😊"
    enviar_whatsapp_texto_y_guardar(numero, texto + "\n\nÓptica IC\nInnovación y Calidad")

    if vencida:
        _avisar(numero, "PEDIDO CON ENTREGA VENCIDA: EL CLIENTE PREGUNTA", texto_ticket,
                f"Ticket {ticket.numero}. Confírmale la nueva hora de entrega.")
        ConversacionWhatsApp.objects.filter(numero=numero).update(modo="HUMANO", estado="ASESOR",
                                                                 estado_desde=timezone.now())
    return True


@login_required
def bandeja_whatsapp(request):
    """
    Bandeja por páginas. Antes se leían todos los mensajes y se hacían
    3 consultas por conversación (miles de consultas por carga).
    Ahora se pide a la base solo la página visible.
    """
    from django.db.models import Count, Max, Q
    from core.paginacion import paginar

    q = (request.GET.get("q") or "").strip()

    ultimos = (
        MensajeWhatsApp.objects.values("numero")
        .annotate(ultimo=Max("creado"))
        .order_by("-ultimo")
    )

    if q:
        digitos = "".join(c for c in q if c.isdigit())
        numeros_clientes = []
        if not digitos:
            numeros_clientes = [
                "51" + t[-9:] for t in Cliente.objects.filter(nombre__icontains=q)
                .exclude(telefono__isnull=True).values_list("telefono", flat=True)[:200]
                if t and len("".join(c for c in t if c.isdigit())) >= 9
            ]
            ultimos = ultimos.filter(Q(numero__in=numeros_clientes) | Q(nombre__icontains=q))
        else:
            ultimos = ultimos.filter(numero__contains=digitos[-9:])

    pagina, filtros = paginar(request, ultimos, 30)
    numeros = [r["numero"] for r in pagina]

    no_leidos = dict(
        MensajeWhatsApp.objects.filter(numero__in=numeros, tipo="ENTRANTE", leido=False)
        .values("numero").annotate(n=Count("id")).values_list("numero", "n")
    )
    conversaciones = {c.numero: c for c in ConversacionWhatsApp.objects.filter(numero__in=numeros)}
    clientes = {}
    for c in Cliente.objects.filter(telefono__in=[n[2:] if n.startswith("51") else n for n in numeros]):
        clientes.setdefault(c.telefono, c)

    lista = []
    for r in pagina:
        numero = r["numero"]
        ultimo_msg = (
            MensajeWhatsApp.objects.filter(numero=numero).order_by("-creado", "-pk").first()
        )
        conversacion = conversaciones.get(numero)
        if conversacion is None:
            conversacion, _ = ConversacionWhatsApp.objects.get_or_create(
                numero=numero, defaults={"modo": "BOT", "estado": "INICIO"}
            )
        numero_sin_51 = numero[2:] if numero.startswith("51") else numero
        cliente = clientes.get(numero_sin_51)
        nombre_mostrar = (
            nombre_corto_cliente(cliente.nombre) if cliente
            else ultimo_msg.nombre if ultimo_msg and ultimo_msg.nombre
            else "Cliente"
        )
        lista.append({
            # El número completo solo se envía a la plantilla
            # si el rol del usuario lo permite.
            "numero_mostrar": numero_para_usuario(numero, request.user),
            "conversacion_id": conversacion.id,
            "nombre": nombre_mostrar,
            "ultimo_mensaje": ultimo_msg.mensaje if ultimo_msg else "",
            "ultimo": ultimo_msg.creado if ultimo_msg else None,
            "modo": conversacion.modo,
            "no_leidos": no_leidos.get(numero, 0),
        })

    return render(request, "whatsapp/bandeja.html", {
        "conversaciones": lista,
        "pagina": pagina,
        "filtros": filtros,
        "q": q,
    })

# ============================================================
# CHAT WHATSAPP
# ============================================================
@login_required
def chat_whatsapp(request, conversacion_id):

    # ========================================================
    # 1. OBTENER CONVERSACIÓN Y NÚMERO
    # ========================================================
    #
    # El número se obtiene de la base de datos a partir del ID.
    # Nunca viaja en la URL.
    # ========================================================

    conversacion = get_object_or_404(
        ConversacionWhatsApp,
        pk=conversacion_id
    )

    try:
        numero = normalizar_numero(conversacion.numero)
    except ValueError:
        print("Número inválido en chat WhatsApp. Conversación:", conversacion.id)
        return redirect("bandeja_whatsapp")

    numero_sin_51 = (
        numero[2:]
        if numero.startswith("51")
        else numero
    )

    posibles_numeros = [
        numero,
        numero_sin_51,
    ]

    # ========================================================
    # 2. CONVERSACIÓN
    # ========================================================
    #
    # Ya se obtuvo en el paso 1.
    # Si está en HUMANO, NO modificamos conversacion.modo.

    # ========================================================
    # 3. ENVÍO MANUAL
    # ========================================================

    if request.method == "POST":

        # Si alguien del equipo responde, el bot deja de contestar en esta
        # conversación (antes seguía respondiendo encima del asesor). Vuelve
        # solo después de HUMANO_CADUCA sin mensajes del equipo, o con "0".
        if conversacion.modo != "HUMANO":
            conversacion.modo = "HUMANO"
            conversacion.estado = "ASESOR"
            conversacion.save()

        texto = request.POST.get(
            "mensaje",
            ""
        ).strip()

        archivo = request.FILES.get(
            "archivo"
        )

        print("===================================")
        print("=== ENVÍO MANUAL DESDE CHAT ===")
        print("CONVERSACIÓN:", conversacion.id)
        print("USUARIO:", request.user.username)
        print("MODO:", conversacion.modo)
        print("TEXTO:", texto)

        if archivo:
            print("ARCHIVO:", archivo.name)
            print("TIPO:", archivo.content_type)
        else:
            print("ARCHIVO: Ninguno")

        print("===================================")

        # ====================================================
        # 4. SI HAY ARCHIVO
        # ====================================================
        #
        # Si existe archivo + texto:
        #
        # el texto será el caption del archivo.
        #
        # NO enviamos además un mensaje de texto separado.
        # Así evitamos mensajes duplicados.
        # ====================================================

        if archivo:

            media_id = subir_media_whatsapp(
                archivo
            )

            if not media_id:

                print(
                    "ERROR: No se pudo subir "
                    "el archivo a WhatsApp."
                )

            else:

                tipo_archivo = (
                    archivo.content_type or ""
                )

                wa_message_id = None
                mensaje_registro = ""

                # ============================================
                # PDF
                # ============================================

                if tipo_archivo == "application/pdf":

                    print("ENVIANDO PDF...")

                    wa_message_id = (
                        enviar_whatsapp_pdf(
                            numero=numero,
                            media_id=media_id,
                            filename=archivo.name,
                            caption=texto if texto else "",
                        )
                    )

                    mensaje_registro = (
                        texto
                        if texto
                        else f"PDF enviado: {archivo.name}"
                    )

                # ============================================
                # IMAGEN
                # ============================================

                elif tipo_archivo in [
                    "image/jpeg",
                    "image/png",
                    "image/webp",
                ]:

                    print("ENVIANDO IMAGEN...")

                    wa_message_id = (
                        enviar_whatsapp_imagen(
                            numero=numero,
                            media_id=media_id,
                            caption=texto if texto else "",
                        )
                    )

                    mensaje_registro = (
                        texto
                        if texto
                        else f"Imagen enviada: {archivo.name}"
                    )

                # ============================================
                # TIPO NO PERMITIDO
                # ============================================

                else:

                    print(
                        "TIPO DE ARCHIVO NO PERMITIDO:",
                        tipo_archivo
                    )

                # ============================================
                # GUARDAR ARCHIVO EN LA BANDEJA
                # ============================================

                if wa_message_id:

                    # subir_media_whatsapp() pudo haber
                    # avanzado el puntero del archivo.
                    archivo.seek(0)

                    MensajeWhatsApp.objects.create(
                        numero=numero,
                        tipo="SALIENTE",
                        mensaje=mensaje_registro,
                        archivo=archivo,
                        wa_message_id=wa_message_id,
                        estado="ENVIADO",
                        enviado_por=request.user,
                    )

                    print(
                        "ARCHIVO GUARDADO EN BANDEJA"
                    )

                    print(
                        "WA_MESSAGE_ID:",
                        wa_message_id
                    )

                else:

                    print(
                        "NO SE GUARDÓ EL ARCHIVO "
                        "COMO ENVIADO PORQUE META "
                        "NO DEVOLVIÓ WA_MESSAGE_ID."
                    )

        # ====================================================
        # 5. SI NO HAY ARCHIVO, PERO HAY TEXTO
        # ====================================================

        elif texto:

            print(
                "ENVIANDO MENSAJE DE TEXTO MANUAL..."
            )

            wa_message_id = enviar_whatsapp_texto(
                numero,
                texto,
                devolver_id=True,
            )

            if wa_message_id:

                MensajeWhatsApp.objects.create(
                    numero=numero,
                    tipo="SALIENTE",
                    mensaje=texto,
                    wa_message_id=wa_message_id,
                    estado="ENVIADO",
                    enviado_por=request.user,
                )

                print(
                    "MENSAJE MANUAL GUARDADO"
                )

                print(
                    "WA_MESSAGE_ID:",
                    wa_message_id
                )

            else:

                print(
                    "NO SE PUDO ENVIAR "
                    "EL MENSAJE DE TEXTO."
                )

        # ====================================================
        # 6. POST VACÍO
        # ====================================================

        else:

            print(
                "No hay texto ni archivo para enviar."
            )

        # ====================================================
        # 7. REDIRECCIONAR AL CHAT
        # ====================================================

        return redirect(
            "chat_whatsapp",
            conversacion_id=conversacion.id
        )

    # ========================================================
    # 8. MARCAR MENSAJES ENTRANTES COMO LEÍDOS EN DJANGO
    # ========================================================

    MensajeWhatsApp.objects.filter(
        numero__in=posibles_numeros,
        tipo="ENTRANTE",
        leido=False
    ).update(
        leido=True
    )

    # ========================================================
    # 9. CARGAR HISTORIAL
    # ========================================================

    mensajes = (
        MensajeWhatsApp.objects
        .filter(
            numero__in=posibles_numeros
        )
        .order_by("creado")
    )

    # ========================================================
    # 10. MOSTRAR CHAT
    # ========================================================

    return render(
        request,
        "whatsapp/chat.html",
        {
            "numero_mostrar": numero_para_usuario(numero, request.user),
            "messenger": _info_messenger(numero),
            "mensajes": mensajes,
            "conversacion": conversacion,
        }
    )

@login_required
@require_POST
def cambiar_modo_whatsapp(request, conversacion_id):
    conversacion = get_object_or_404(
        ConversacionWhatsApp,
        pk=conversacion_id
    )

    if conversacion.modo == "BOT":
        conversacion.modo = "HUMANO"
    else:
        conversacion.modo = "BOT"
        conversacion.estado = "INICIO"

    conversacion.save()

    return redirect("chat_whatsapp", conversacion_id=conversacion.id)
    

def transferir_a_asesor(numero, texto_original):

    numero = normalizar_numero(numero)

    conversacion, created = ConversacionWhatsApp.objects.get_or_create(
        numero=numero,
        defaults={
            "modo": "BOT",
            "estado": "INICIO",
        }
    )

    # Evitar avisos duplicados si ya está con un asesor
    if conversacion.modo == "HUMANO":
        print("El cliente ya está en modo HUMANO:", numero)
        return

    # Activar atención humana
    conversacion.modo = "HUMANO"
    conversacion.estado = "ASESOR"
    conversacion.save()

    # Avisar al asesor
    try:
        resultado_aviso = avisar_asesor(
            f"🚨 CLIENTE REQUIERE ATENCIÓN HUMANA\n\n"
            f"Cliente {canal_cliente(numero)}\n"
            f"Mensaje recibido: {texto_original}\n\n"
            f"Responder lo antes posible."
        )

        print("RESULTADO AVISO ASESOR:", resultado_aviso)

    except Exception as e:
        print("ERROR AVISANDO AL ASESOR:", str(e))

    # Informar al cliente
    enviar_whatsapp_texto_y_guardar(
        numero,
        "Gracias por escribirnos 😊\n\n"
        "Tu solicitud ha sido derivada a nuestro equipo.\n"
        "Un asesor de Óptica IC continuará la atención en breve.\n\n"
        "Para volver al menú principal escribe 0️⃣"
    )


    