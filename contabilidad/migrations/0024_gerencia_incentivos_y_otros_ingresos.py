"""
06/12/2026:
- 62107 Incentivos al personal (Puntos IC) y su concepto COM-PER-PIC.
- 75903 Otros ingresos diversos (para clasificar ingresos manuales de caja).
- Propuestas mensuales: sueldos de gerencia (Jerry y Hellen), pago de Puntos IC
  y bono de ventas (estos dos se calculan solos desde Puntos IC).
"""
from django.db import migrations


def _cuenta(Cuenta, codigo, nombre, padre_cod, pcge, naturaleza, tipo):
    c = Cuenta.objects.filter(codigo=codigo).first()
    if c:
        return c
    padre = Cuenta.objects.filter(codigo=padre_cod).first()
    if not padre:
        return None
    return Cuenta.objects.create(codigo=codigo, nombre=nombre, codigo_pcge=pcge, cuenta_padre=padre, tipo=tipo,
                                 naturaleza=naturaleza, estado_financiero="ER", nivel=2, acepta_movimientos=True)


def aplicar(apps, schema_editor):
    Cuenta = apps.get_model("contabilidad", "CuentaContable")
    Concepto = apps.get_model("contabilidad", "ConceptoOperacion")
    Gasto = apps.get_model("contabilidad", "GastoRecurrente")

    pic = _cuenta(Cuenta, "62107", "Incentivos al personal (Puntos IC)", "62", "62", "DEUDORA", "GASTO")
    _cuenta(Cuenta, "75903", "Otros ingresos diversos", "75", "759", "ACREEDORA", "INGRESO")

    comis = Concepto.objects.filter(codigo="COM-PER-COM").first()
    concepto_pic = Concepto.objects.filter(codigo="COM-PER-PIC").first()
    if pic and comis and not concepto_pic:
        concepto_pic = Concepto.objects.create(
            codigo="COM-PER-PIC", nombre="Incentivos Puntos IC", tipo_operacion=comis.tipo_operacion,
            palabras_clave="puntos ic, incentivo, bono puntos", sinonimos="puntos ic",
            es_variable=True, activo=True, cuenta_contable=pic, concepto_padre_id=comis.concepto_padre_id,
            categoria_gerencial_id=comis.categoria_gerencial_id, centro_costo_id=comis.centro_costo_id)

    yape = Cuenta.objects.filter(codigo="10401").first()
    adm = Concepto.objects.filter(codigo="ADM-PER-SUELDO").first()
    nuevos = [
        ("Sueldo Gerente General (Jerry)", adm, "FIJO",
         "Sueldo del gerente general. Pon el monto en Admin › Gastos recurrentes."),
        ("Sueldo Gerenta de Operaciones (Hellen)", adm, "FIJO",
         "Sueldo de la gerenta de operaciones. Pon el monto en Admin › Gastos recurrentes."),
        ("Pago de Puntos IC", concepto_pic, "PUNTOS_IC",
         "Se calcula solo con el cierre del mes de Puntos IC."),
        ("Bono de ventas del equipo", comis, "BONO_VENTAS",
         "Se calcula solo con el bono de ventas de Puntos IC."),
    ]
    # Si Hellen o Jerry figuran como trabajadores, la 0022 les creó un sueldo de vendedor: se reemplaza por el de gerencia.
    for g in Gasto.objects.filter(tipo="FIJO", monto=0, concepto__codigo="COM-PER-SUELDO"):
        if any(n in g.nombre.lower() for n in ("hellen", "helen", "jerry")):
            g.activo = False
            g.observacion = "Reemplazado por el sueldo de gerencia."
            g.save(update_fields=["activo", "observacion"])

    for nombre, concepto, tipo, obs in nuevos:
        if concepto and not Gasto.objects.filter(nombre=nombre).exists():
            Gasto.objects.create(nombre=nombre, concepto=concepto, tipo=tipo, monto=0, dia=30, forma_pago="BANCO",
                                 cuenta_pago=yape, medios="", observacion=obs)


class Migration(migrations.Migration):

    dependencies = [
        ("contabilidad", "0023_gasto_tipos_incentivos"),
    ]

    operations = [
        migrations.RunPython(aplicar, migrations.RunPython.noop),
    ]
