from django.db import models

from datetime import datetime
from django.utils import timezone

# Create your models here.
from django.db import models

from django.utils.text import slugify

class Proveedor(models.Model):
    ruc = models.CharField(max_length=11, unique=True)
    nombre = models.CharField(max_length=150)
    direccion = models.CharField(max_length=200, blank=True, null=True)
    telefono = models.CharField(max_length=20, blank=True, null=True)
    email = models.EmailField(blank=True, null=True)
    activo = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.nombre} - {self.ruc}"

class Compra(models.Model):
    proveedor = models.ForeignKey(Proveedor, on_delete=models.PROTECT)
    fecha = models.DateField()
    tipo_comprobante = models.CharField(max_length=20, choices=[
        ('FA', 'Factura'),
        ('BO', 'Boleta'),
        ('NC', 'Nota de crédito'),
    ])
    serie = models.CharField(max_length=4)
    numero = models.CharField(max_length=8)
    total = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    def __str__(self):
        return f"{self.tipo_comprobante}-{self.serie}-{self.numero}"
    

class DetalleCompra(models.Model):
    compra = models.ForeignKey(Compra, on_delete=models.CASCADE, related_name='detalles')
    producto = models.ForeignKey('Producto', on_delete=models.PROTECT)
    cantidad = models.DecimalField(max_digits=10, decimal_places=2)
    precio_compra = models.DecimalField(max_digits=10, decimal_places=2)
    precio_venta = models.DecimalField(max_digits=10, decimal_places=2)
    subtotal = models.DecimalField(max_digits=10, decimal_places=2)

    def __str__(self):
        return f"{self.producto.descripcion} x {self.cantidad}"



class Producto(models.Model):
    TIPO_CHOICES = [
        ('Monturas oftálmicas', 'Monturas oftálmicas'),
        ('Monturas Solares', 'Monturas Solares'),
        ('Lentes de Contacto', 'Lentes de Contacto'),
        ('Monturas de Marca', 'Monturas de Marca'),
        ('Líquidos', 'Líquidos'),
        ('Accesorios', 'Accesorios'),  
    ]

    CATEGORIA_CHOICES = [
        ('Mujer', 'Mujer'),
        ('Hombre', 'Hombre'),
        ('Nino', 'Nino'), 
    ]

    FORMA_CHOICES = [
        ('Agatado', 'Agatado'),
        ('Almendra', 'Almendra'),
        ('Aviador', 'Aviador'),
        ('Cuadrado', 'Cuadrado'),
        ('Rectangular', 'Rectangular'),
        ('Redondo', 'Redondo'),
        ('Ovalado', 'Ovalado'),
        ('Exagonal', 'Exagonal'),
        ('Curvo', 'Curvo'),
        ('Otros', 'Otros'),  
    ]

    MATERIAL_CHOICES = [
        ('Fibra de carbono', 'Fibra de carbono'),
        ('Acetato', 'Acetato'),
        ('Carey', 'Carey'),
        ('TR90', 'TR90'),
        ('Aluminium', 'Aluminium'),
        ('Titanio', 'Titanio'),
        ('Metal', 'Metal'),
        ('Engomado', 'Engomado'),
        ('Otros', 'Otros'),  
    ]
    MARCA_CHOICES = [
        ('Ray-Ban', 'Ray-Ban'),
        ('Ray-Ban', 'Ray-Ban'),
        ('OaKley', 'OaKley'),
        ('Nike', 'Nike'),
        ('Guess', 'Guess'),
        ('Tommy-Hilfiger', 'Tommy-Hilfiger'),
        ('Arnette', 'Arnette'),
        ('Nano', 'Nano'),
        ('AX', 'Armani Exchange'),
        ('Emporio', 'Emporio Armani'),
        ('Skechers', 'Skechers'),
        ('Harley', 'Harley Davidson'),
        ('Police', 'Police'),
        ('Adidas', 'Adidas'),
        ('Fila', 'Fila'),
        ('Polo', 'Polo'),
        ('Timberland', 'Timberland'),
        ('Ralph', 'Ralph'),
        ('Carolina', 'Carolina Herrera'),
        ('Tous', 'Tous'),
        ('Vogue', 'Vogue'),

        ('Lacoste', 'Lacoste'),      # nueva
        ('Razza', 'Razza'),          # nueva
        ('Fiorela Conti', 'Fiorella Conti'),          # nueva
        ('Converse', 'Converse'),
		('Calvin Klein', 'Calvin Klein'),

        ('Acuvue', 'Acuvue'),
        ('Air-Optix', 'Air-Optix'),
        ('Dailies-Aqua', 'Dailies-Aqua'),
        ('Freshlook', 'Freshlook'),
        ('Licryl', 'Licryl'),
        ('Soflens', 'Soflens'),
        ('Purevision', 'Purevision'),
		('Otros', 'Otros'),
		
    ]
    CONDICION_CHOICES = [
        ('Miopia-e-Hipermetropia', 'Miopia-e-Hipermetropia'),
        ('Astigmatismo', 'Astigmatismo'),
        ('Presbicia', 'Presbicia'),
    ]

    USO_CHOICES = [
        ('Diario', 'Diario'),
        ('Mensual', 'Mensual'),
        ('Anual', 'Anual'),
        ('Cosmetico', 'Cosmetico'),
    ]

    TALLA_CHOICES = [
        ('Grande', 'Grande'),
        ('Mediana', 'Mediana'),
        ('Chica', 'Chica'),
    ]

    cod = models.CharField(max_length=20, unique=True)  # por ej. COD-001
    tipo= models.CharField(max_length=50, choices=TIPO_CHOICES, null=True, blank=True)
    nuevo = models.BooleanField(default=False, null=True, blank=True)
    marca = models.CharField(max_length=20, choices=MARCA_CHOICES, blank=True, null=True)
    categoria= models.CharField(max_length=20, choices=CATEGORIA_CHOICES, null=True, blank=True)
    material = models.CharField(max_length=20, choices=MATERIAL_CHOICES, null=True, blank=True)
    forma = models.CharField(max_length=20, choices=FORMA_CHOICES, null=True, blank=True)
    color = models.CharField(max_length=20, null=True, blank=True)   
    talla_luna = models.CharField(max_length=5, null=True, blank=True)    
    puente = models.CharField(max_length=5, null=True, blank=True)
    largo = models.CharField(max_length=5, null=True, blank=True)
    ancho = models.CharField(max_length=5, null=True, blank=True)
    altura = models.CharField(max_length=5, null=True, blank=True)    
    descripcion = models.CharField(max_length=200, null=True, blank=True)              # ej. LUNA BLANCA 1.56
    precio_compra = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    precio_venta = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    precio_anterior = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    stock = models.IntegerField(default=0, blank=True, null=True)                 # stock actual
    talla = models.CharField(max_length=50, choices=TALLA_CHOICES, null=True, blank=True)       # si aplica
    activo = models.BooleanField(default=True, blank=True, null=True)             # por si luego das de baja productos   
    costo_promedio = models.DecimalField(max_digits=10, decimal_places=4, default=0, blank=True, null=True)
    imagenF = models.ImageField(upload_to="productos/", blank=True, null=True)
    imagenD = models.ImageField(upload_to="productos/", blank=True, null=True)
    imagenL = models.ImageField(upload_to="productos/", blank=True, null=True)
    condicion = models.CharField(max_length=50, choices=CONDICION_CHOICES, null=True, blank=True)
    uso = models.CharField(max_length=20, choices=USO_CHOICES, null=True, blank=True)

    slug = models.SlugField(max_length=300, unique=True, blank=True, null=True)
  


    def __str__(self):
        return f"{self.cod} - {self.descripcion}"
    
    def save(self, *args, **kwargs):
        if not self.slug:
            base = f"{self.marca or ''} {self.descripcion or ''} {self.cod or ''}".strip()
            self.slug = slugify(base)

        original_slug = self.slug
        contador = 1
        while Producto.objects.exclude(pk=self.pk).filter(slug=self.slug).exists():
            self.slug = f"{original_slug}-{contador}"
            contador += 1

        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse('producto_detalle', kwargs={'slug': self.slug})    




class Cliente(models.Model):
    OPTOMETRA_CHOICES = [
        ('Hellen', 'Hellen'),
        ('Xiomara', 'Xiomara'),
        ('Karen', 'Karen'),
        ('Javier', 'Javier'),
        ('Lucita', 'Lucita'),
        ('Óptica_IC', 'Óptica IC'),        
        ('Solidaridad', 'Solidaridad'),
        ('La Luz', 'La Luz'),
        ('Ñahui', 'Ñahui'),
        ('Internacional', 'Internacional'),
        ('Opeluce', 'Opeluce'),
        ('Otras_Clinicas', 'Otras Clinicas'),
        ('Blanquita', 'Blanquita'),
        ('Rojita', 'Rojita'),
        ('Paola', 'Paola'),
        ('Denis', 'Denis'),
        ('Otros', 'Otros'),
        ]


    DNI = models.CharField(max_length=20, blank=True, null=True)
    nombre = models.CharField(max_length=255)
    telefono = models.CharField(max_length=20, blank=True, null=True)
    Edad = models.FloatField(max_length=3, null=True, blank=True)    
    fecha_registro = models.DateField(default=timezone.localdate)
    Optometra = models.CharField(max_length=20, choices=OPTOMETRA_CHOICES, null=True, blank=True) 

    fecha_ultima_reactivacion = models.DateField(
        null=True,
        blank=True
    )

    excluir_reactivacion = models.BooleanField(
        default=False
    )

    # Seguimiento de renovación por cliente (ver core/seguimiento.py)
    fecha_ultima_renovacion = models.DateField(
        null=True,
        blank=True
    )

    # Fecha en que se retiró al cliente de la lista de renovación
    # sin enviarle mensaje. Vuelve a aparecer si compra de nuevo.
    renovacion_descartada = models.DateField(
        null=True,
        blank=True
    )


    def __str__(self):
        return self.nombre

class ReactivacionWhatsApp(models.Model):
    cliente = models.ForeignKey(
        Cliente,
        on_delete=models.CASCADE,
        related_name="reactivaciones"
    )

    fecha_envio = models.DateTimeField(auto_now_add=True)

    categoria = models.CharField(max_length=10)

    monto_maximo = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )

    respondio = models.BooleanField(default=False)

    genero_venta = models.BooleanField(default=False)

    observacion = models.TextField(blank=True)

class MedidaVista(models.Model):
    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE, related_name='medidas')
    #fecha_registro = models.DateField(default=timezone.localdate)
    fecha_registro = models.DateField(blank=True, null=True)
    Optometra = models.CharField(max_length=150, blank=True, null=True)


    esf_lejos_OD = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    cil_lejos_OD = models.DecimalField(max_digits=6, decimal_places=2, default=0.00)
    eje_lejos_OD = models.DecimalField(max_digits=6, decimal_places=0, default=0)
    DIP_lejos_OD = models.FloatField(max_length=6, default=0)
    Add_lejos_OD = models.DecimalField(max_digits=6, decimal_places=2 ,null=True, blank=True, default=0.00)
    AV_lejos_OD = models.CharField(max_length=6, null=True, blank=True, default=0)
    
    esf_lejos_OI = models.DecimalField(max_digits=6, decimal_places=2, default=0.00)    
    cil_lejos_OI = models.DecimalField(max_digits=6, decimal_places=2, default=0.00)
    eje_lejos_OI = models.DecimalField(max_digits=6, decimal_places=0, default=0)
    DIP_lejos_OI = models.FloatField(max_length=6, default=0)
    Add_lejos_OI = models.DecimalField(max_digits=6,decimal_places=2, default=0.00)
    AV_lejos_OI = models.CharField(max_length=6, null=True, blank=True, default=0)

    esf_cerca_OD = models.DecimalField(max_digits=6, decimal_places=2, default=0.00 )
    cil_cerca_OD = models.DecimalField(max_digits=6, decimal_places=2, default=0.00)
    eje_cerca_OD = models.DecimalField(max_digits=6, decimal_places=0, default=0)
    DIP_cerca_OD = models.FloatField(max_length=6, default=0)
    AV_cerca_OD = models.CharField(max_length=6, null=True, blank=True, default=0)
    
    esf_cerca_OI = models.DecimalField(max_digits=6, decimal_places=2, default=0.00)
    cil_cerca_OI = models.DecimalField(max_digits=6, decimal_places=2, default=0.00)
    eje_cerca_OI = models.DecimalField(max_digits=6, decimal_places=0, default=0)
    DIP_cerca_OI = models.FloatField(max_length=6, default=0)
    AV_cerca_OI = models.CharField(max_length=6, null=True, blank=True, default=0)

    descripcion = models.CharField(max_length=255, null=True, blank=True)

    def __str__(self):
        return f'Medidas de {self.cliente.nombre}'


class Venta(models.Model):
    factura = models.CharField(max_length=4, blank=True, null=True)
    fecha = models.DateTimeField(auto_now_add=True, blank=True, null=True)
    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE, blank=True, null=True)
    descripcion = models.CharField(max_length=255, null=True, blank=True)
    total = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)

    def __str__(self):
        return f'Venta {self.id} - {self.fecha}'

class Gasto(models.Model):
    descripcion = models.CharField(max_length=255)
    monto = models.DecimalField(max_digits=10, decimal_places=2)
    fecha = models.DateField()

    def __str__(self):
        return self.descripcion


class TipoLunas(models.Model):
    ENFOQUE_CHOICES = [
        ('Monofocal', 'Monofocal'),
        ('Bifocal_Fla', 'Bifocal Flat Top:'),
        ('Bifocal_in', 'Bifocal Invisible:'),
        ('Multifocal', 'Multifocal'),
        ('Lentes_Contac', 'Lentes de Contacto'),
    ]

    TIPO_MULTIFOCAL_CHOICES = [
        ('Convencional', 'Convencional:'),
        ('Digital', 'Digital:'),
    ]

    MARCA_MULTIFOCAL_CHOICES = [
        ('Essilor', 'Essilor'),
        ('Varilux', 'Varilux'),
        ('Adaptar', 'Adaptar'),
        ('Good', 'Good'),
        ('Amplitud', 'Amplitud'),
        ('Digital', 'Digital'),

    ]

    MATERIAL_CHOICES = [
        ('Vidrio', 'Vidrio'),
        ('Resina', 'Resina'),
        ('Policarbonato', 'Policarbonato'),
        ('Futurex', 'Futurex'),   
    ]

    TRATAMIENTO_CHOICES = [
        ('sin_tratamiento', 'Sin tratamiento'),
        ('UV', 'UV'),
        ('AR', 'UV + AR'),
        ('Blue', 'UV + AR + Blue Protect'),
        ('Fotocromatico', 'UV + AR + Fotocromático'),
        ('FotoBlue', 'UV + AR + Blue Protect + Fotomatic'),
        ('Transition', 'UV + AR + Transition'),
    ]

    COLOR_CHOICES = [
        ('Azul', 'Azul'),
        ('Verde', 'Verde'),
        ('Gris', 'Gris'),
        ('Marron', 'Marrón'),
        ('Rosado', 'Rosado'),
        ('Verde', 'Verde grafito'),
        ('zafiro', 'Zafiro'),
        ('ambar', 'ámbar'),
        ('esmeralda', 'Esmeralda'),
        ('rubi', 'Rubí'),
    ]

    FABRICACION_CHOICES = [
        ('Curva', 'Curva'),
        ('Reduccion', 'Reducción'),
        ('AltoIndice', 'Alto Índice')
    ]

    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE, related_name='lunas')  # 👈 este es el campo faltante
    enfoque = models.CharField(max_length=20, choices=ENFOQUE_CHOICES,null=True, blank=True)
    tipo_multifocal = models.CharField(max_length=20, choices=TIPO_MULTIFOCAL_CHOICES, null=True, blank=True)
    marca_multifocal = models.CharField(max_length=20, choices=MARCA_MULTIFOCAL_CHOICES, null=True, blank=True)
    material = models.CharField(max_length=20, choices=MATERIAL_CHOICES, null=True, blank=True)
    tratamiento = models.CharField(max_length=20, choices=TRATAMIENTO_CHOICES, null=True, blank=True)
    colorfotosensible = models.CharField(max_length=20, choices=COLOR_CHOICES, null=True, blank=True)
    fabricacion = models.CharField(max_length=20, choices=FABRICACION_CHOICES, null=True, blank=True)

    def __str__(self):
        return f"{self.enfoque} - {self.tipo_multifocal} - {self.material}"


class Temporal(models.Model):
    DNI = models.CharField(max_length=20, blank=True, null=True)
    nombre = models.CharField(max_length=255, blank=True)
    telefono = models.CharField(max_length=20, blank=True, null=True)
    Edad = models.FloatField(max_length=3, null=True, blank=True)    
    fecha_registro = models.DateTimeField(auto_now_add=True, blank=True)

    lunas = models.CharField(max_length=255, blank=True)
    monturas = models.CharField(max_length=255, blank=True)

    esf_lejos_OD = models.DecimalField(max_digits=10, decimal_places=2, blank=True)
    cil_lejos_OD = models.DecimalField(max_digits=6, decimal_places=2, blank=True)
    eje_lejos_OD = models.DecimalField(max_digits=6, decimal_places=0, blank=True)
    DIP_lejos_OD = models.FloatField(max_length=6, blank=True)
    Add_lejos_OD = models.DecimalField(max_digits=6, decimal_places=0 ,null=True, blank=True)
    AV_lejos_OD = models.FloatField(max_length=6, null=True, blank=True)
    
    esf_lejos_OI = models.DecimalField(max_digits=6, decimal_places=2, blank=True)    
    cil_lejos_OI = models.DecimalField(max_digits=6, decimal_places=2, blank=True)
    eje_lejos_OI = models.DecimalField(max_digits=6, decimal_places=0, blank=True)
    DIP_lejos_OI = models.FloatField(max_length=6, blank=True)
    Add_lejos_OI = models.DecimalField(max_digits=6,decimal_places=2, null=True, blank=True)
    AV_lejos_OI = models.FloatField(max_length=6, null=True, blank=True)

    esf_cerca_OD = models.DecimalField(max_digits=6, decimal_places=2, blank=True)
    cil_cerca_OD = models.DecimalField(max_digits=6, decimal_places=2, blank=True)
    eje_cerca_OD = models.DecimalField(max_digits=6, decimal_places=2, blank=True)
    DIP_cerca_OD = models.FloatField(max_length=6, blank=True)
    AV_cerca_OD = models.FloatField(max_length=6, null=True, blank=True)
    
    esf_cerca_OI = models.DecimalField(max_digits=6, decimal_places=2, blank=True)
    cil_cerca_OI = models.DecimalField(max_digits=6, decimal_places=2, blank=True)
    eje_cerca_OI = models.DecimalField(max_digits=6, decimal_places=2, blank=True)
    DIP_cerca_OI = models.FloatField(max_length=6, blank=True)
    AV_cerca_OI = models.FloatField(max_length=6, null=True, blank=True)

    def __str__(self):
        return self.nombre


# Implementacion de facturas
from django.db import models
from .models import Cliente  # Asegúrate de importar Cliente si está en otro archivo

class TicketVenta(models.Model):
    numero = models.PositiveIntegerField()
    cliente = models.ForeignKey(Cliente, on_delete=models.SET_NULL, null=True)
    vendedor = models.CharField(max_length=100)
    fecha_emision = models.DateField(default=timezone.now)
    hora_emision = models.TimeField(auto_now_add=True)
    fecha_entrega = models.CharField(max_length=20, blank=True, null=True)
    hora_entrega = models.CharField(max_length=20, blank=True, null=True)
    total = models.DecimalField(max_digits=10, decimal_places=2)
    a_cuenta = models.DecimalField(max_digits=10, decimal_places=2)
    saldo = models.DecimalField(max_digits=10, decimal_places=2)
    puntos_ic = models.PositiveIntegerField(default=0)

    def __str__(self):
        cliente = self.cliente.nombre if self.cliente else 'Sin cliente'
        return f"Recibo N° {self.numero} - {cliente}"


class DetalleTicketVenta(models.Model):
    ticket_numero = models.ForeignKey(TicketVenta, related_name='detalles', on_delete=models.CASCADE)
    
    producto = models.ForeignKey('Producto', on_delete=models.PROTECT, null=True, blank=True)
    
    descripcion = models.TextField()
    cantidad = models.PositiveIntegerField()
    precio = models.DecimalField(max_digits=10, decimal_places=2)

    def __str__(self):
        # Muestra el número real del ticket:
        num = getattr(self.ticket_numero, "numero", 0)
        return f"{num:06d} - {self.descripcion[:30]}"

class ReciboCorrelativo(models.Model):
    numero_actual = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"Recibo N° {self.numero_actual}"

from decimal import Decimal
from django.utils import timezone

class KardexMovimiento(models.Model):
    TIPO_CHOICES = (
        ('IN', 'Entrada'),
        ('OUT', 'Salida'),
    )

    producto = models.ForeignKey(
        'Producto',
        on_delete=models.CASCADE,
        related_name='kardex'
    )

    fecha = models.DateTimeField(default=timezone.now)

    tipo = models.CharField(
        max_length=3,
        choices=TIPO_CHOICES
    )

    cantidad = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )

    costo_unitario = models.DecimalField(
        max_digits=10,
        decimal_places=4
    )

    costo_total = models.DecimalField(
        max_digits=12,
        decimal_places=4
    )

    stock_anterior = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )

    stock_actual = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )

    costo_promedio = models.DecimalField(
        max_digits=10,
        decimal_places=4
    )

    # Referencias
    compra = models.ForeignKey(
        'Compra',
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    ticket = models.ForeignKey(
        'TicketVenta',
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    ajuste = models.ForeignKey(
        'AjusteInventario',
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    class Meta:
        ordering = ['fecha']

    def __str__(self):
        return f"{self.producto} {self.tipo} {self.cantidad}"


class CajaDia(models.Model):
    fecha = models.DateField(unique=True)
    saldo_inicial = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    cerrada = models.BooleanField(default=False)
    fecha_cierre = models.DateTimeField(null=True, blank=True)
    observacion = models.CharField(max_length=255, blank=True, default="")


        # ✅ Arqueo por medio de pago
    arqueo_efectivo = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    arqueo_yape = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    arqueo_tarjeta = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    arqueo_transferencia = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)

    # ✅ Diferencias (arqueo - sistema)
    dif_efectivo = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    dif_yape = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    dif_tarjeta = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    dif_transferencia = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)


    def __str__(self):
        return f"Caja {self.fecha} ({'CERRADA' if self.cerrada else 'ABIERTA'})"

    @property
    def total_ingresos(self):
        return self.movimientos.filter(tipo="IN").aggregate(s=models.Sum("monto"))["s"] or Decimal("0.00")

    @property
    def total_egresos(self):
        return self.movimientos.filter(tipo="OUT").aggregate(s=models.Sum("monto"))["s"] or Decimal("0.00")

    @property
    def saldo_final(self):
        return Decimal(self.saldo_inicial) + Decimal(self.total_ingresos) - Decimal(self.total_egresos)


class MovimientoCaja(models.Model):
    TIPO_CHOICES = (("IN", "Ingreso"), ("OUT", "Egreso"))
    MEDIO_CHOICES = (
        ("EFECTIVO", "Efectivo"),
        ("YAPE", "Yape"),
        ("PLIN", "Plin"),
        ("TARJETA", "Tarjeta"),
        ("TRANSFERENCIA", "Transferencia"),
        ("OTRO", "Otro"),
    )
    CATEGORIA_CHOICES = (
        ("VENTA", "Venta"),
        ("COBRANZA", "Cobranza"),
        ("COMPRA", "Compra"),
        ("GASTO", "Gasto"),
        ("AJUSTE", "Ajuste"),
        ("OTRO", "Otro"),
    )
    FUENTE_CHOICES = (
        ("MANUAL", "Manual"),
        ("TICKET", "Ticket"),
        ("COMPRA", "Compra"),
    )

    caja = models.ForeignKey(CajaDia, related_name="movimientos", on_delete=models.CASCADE)
    fecha_hora = models.DateTimeField(default=timezone.now)
    tipo = models.CharField(max_length=3, choices=TIPO_CHOICES)
    medio_pago = models.CharField(max_length=20, choices=MEDIO_CHOICES, default="EFECTIVO")
    categoria = models.CharField(max_length=20, choices=CATEGORIA_CHOICES, default="OTRO")
    descripcion = models.CharField(max_length=255, blank=True, default="")
    monto = models.DecimalField(max_digits=12, decimal_places=2)

    # Enlaces opcionales (si ya tienes estos modelos)
    ticket = models.ForeignKey("TicketVenta", null=True, blank=True, on_delete=models.SET_NULL)
    compra = models.ForeignKey("Compra", null=True, blank=True, on_delete=models.SET_NULL)

    fuente = models.CharField(max_length=20, choices=FUENTE_CHOICES, default="MANUAL")

    # Contabilidad: los movimientos manuales se validan en Contabilidad › Pendientes
    ESTADO_CONTABLE_CHOICES = (
        ("PENDIENTE", "Por validar"),
        ("CONTABILIZADO", "Contabilizado"),
        ("NO_CONTABLE", "No contable"),
    )
    estado_contable = models.CharField(max_length=15, choices=ESTADO_CONTABLE_CHOICES, default="PENDIENTE")
    operacion_contable = models.ForeignKey("contabilidad.OperacionContable", null=True, blank=True,
                                           on_delete=models.SET_NULL, related_name="movimientos_caja")
    asiento_contable = models.ForeignKey("contabilidad.AsientoContable", null=True, blank=True,
                                         on_delete=models.SET_NULL, related_name="movimientos_caja")
    nota_contable = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["-fecha_hora", "-id"]

    def __str__(self):
        return f"{self.caja.fecha} {self.tipo} {self.monto} ({self.medio_pago})"


class PagoTicket(models.Model):
    MEDIO_CHOICES = (
        ("EFECTIVO", "Efectivo"),
        ("YAPE", "Yape"),
        ("TARJETA", "Tarjeta"),
        ("TRANSFERENCIA", "Transferencia"),
    )

    ticket = models.ForeignKey("TicketVenta", on_delete=models.CASCADE, related_name="pagos")
    fecha_hora = models.DateTimeField(default=timezone.now)
    medio_pago = models.CharField(max_length=20, choices=MEDIO_CHOICES)
    monto = models.DecimalField(max_digits=10, decimal_places=2)

    def __str__(self):
        return f"Pago {self.ticket.numero} {self.medio_pago} {self.monto}"


# pantalla TV
class OrdenTrabajo(models.Model):
    ESTADOS = (
        ("LAB_PEDIDO", "Pedido al Laboratorio"),
        ("LAB_EN_PROCESO", "Lunas en fabricación"),
        ("BISELADO", "Lunas en Biselado"),
        ("UV", "En control de calidad"),
        ("LISTO", "Sus lentes ya están listos"),
        ("ENTREGADO", "Entregado"),
    )

    ticket = models.OneToOneField("TicketVenta", on_delete=models.CASCADE, related_name="orden")
    estado = models.CharField(max_length=20, choices=ESTADOS, default="LAB_PEDIDO")

    fecha_hora_creacion = models.DateTimeField(default=timezone.now)
    fecha_hora_ultima_actualizacion = models.DateTimeField(auto_now=True)

    # Timestamps por hito (opcionales pero útiles)
    ts_lab_pedido = models.DateTimeField(null=True, blank=True)
    ts_biselado = models.DateTimeField(null=True, blank=True)
    ts_uv = models.DateTimeField(null=True, blank=True)
    ts_listo = models.DateTimeField(null=True, blank=True)
    ts_entregado = models.DateTimeField(null=True, blank=True)

    encuesta_enviada = models.BooleanField(default=False)
    control_menor_enviado = models.BooleanField(default=False)
    renovacion_enviada = models.BooleanField(default=False)
    fecha_ultimo_control_menor = models.DateField(null=True, blank=True)
    fecha_ultima_renovacion = models.DateField(null=True, blank=True)

    def __str__(self):
        return f"OT Ticket {self.ticket.numero} - {self.estado}"



    def due_datetime(self):
        """
        Convierte fecha_entrega + hora_entrega del Ticket
        Soporta:
        - YYYY-MM-DD + HH:MM
        - DD/MM/YYYY + HH:MM
        - HH:MM a. m. / p. m.
        """
        t = self.ticket
        if not t or not t.fecha_entrega or not t.hora_entrega:
            return None

        from .horas import leer_hora

        fecha_txt = t.fecha_entrega.strip()

        # Acepta "5:30 p. m.", "5:30p. m.", "5:30pm", "17:30", etc.
        hora = leer_hora(t.hora_entrega, estricto=False)
        if hora is None:
            return None

        for f_fmt in ["%Y-%m-%d", "%d/%m/%Y"]:
            try:
                fecha = datetime.strptime(fecha_txt, f_fmt).date()
                return timezone.make_aware(datetime.combine(fecha, hora))
            except ValueError:
                continue

        return None


    def minutos_retraso(self):
        due = self.due_datetime()
        if not due:
            return 0

        # ✅ Freeze del retraso:
        # - ENTREGADO: se fija al momento de entrega
        # - LISTO: se fija al momento que quedó listo
        # - En proceso: sigue corriendo contra ahora
        if self.ts_entregado:
            fin = self.ts_entregado
        elif self.estado == "LISTO" and self.ts_listo:
            fin = self.ts_listo
        else:
            fin = timezone.now()

        delta = fin - due
        mins = int(delta.total_seconds() // 60)
        return mins if mins > 0 else 0


    def a_tiempo(self):
        return self.minutos_retraso() == 0

    def estado_publico(self):
        """
        Texto corto para TV.
        """
        m = dict(self.ESTADOS)
        return m.get(self.estado, self.estado)



from django.db.models import Sum, F, DecimalField, ExpressionWrapper
from decimal import Decimal

def recalcular_totales_ticket(ticket: "TicketVenta"):
    if not ticket:
        return

    total = (
        ticket.detalles.aggregate(
            t=Sum(
                ExpressionWrapper(
                    F("cantidad") * F("precio"),
                    output_field=DecimalField(max_digits=12, decimal_places=2),
                )
            )
        )["t"]
        or Decimal("0.00")
    )

    ticket.total = total

    # saldo = total - a_cuenta
    a_cuenta = ticket.a_cuenta or Decimal("0.00")
    saldo = total - a_cuenta

    # (opcional) evitar saldo negativo
    if saldo < 0:
        saldo = Decimal("0.00")

    ticket.saldo = saldo

    # guardamos SOLO esos campos para no tocar fecha/hora etc.
    ticket.save(update_fields=["total", "saldo"])


# ============================================================
# TOMA DE INVENTARIO Y AJUSTES (control mensual de monturas)
# ============================================================

from django.conf import settings as _settings


TIPOS_MONTURA = (
    "Monturas oftálmicas",
    "Monturas Solares",
    "Monturas de Marca",
)


class TomaInventario(models.Model):
    """
    Conteo físico de monturas con lectora.

    Se hace con la tienda abierta: cada lectura guarda su hora y,
    al cerrar, las ventas registradas después de escanear una
    montura se descuentan del conteo (la montura se contó, pero
    ya no está ni debe estar en el stock del sistema).
    """

    class Estado(models.TextChoices):
        EN_CONTEO = "EN_CONTEO", "En conteo"
        CERRADA = "CERRADA", "Cerrada (por ajustar)"
        AJUSTADA = "AJUSTADA", "Ajustada"
        ANULADA = "ANULADA", "Anulada"

    fecha_inicio = models.DateTimeField(default=timezone.now)
    fecha_cierre = models.DateTimeField(null=True, blank=True)
    estado = models.CharField(
        max_length=12, choices=Estado.choices, default=Estado.EN_CONTEO,
    )
    observacion = models.CharField(max_length=255, blank=True, default="")
    # Toma de apertura: su ajuste se fecha el día 1 del mes y se
    # contabiliza contra Capital (no como faltante/sobrante).
    es_inicial = models.BooleanField(default=False)
    creada_por = models.ForeignKey(
        _settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="tomas_creadas",
    )
    cerrada_por = models.ForeignKey(
        _settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="tomas_cerradas",
    )

    class Meta:
        ordering = ["-fecha_inicio"]
        constraints = [
            models.UniqueConstraint(
                fields=["estado"],
                condition=models.Q(estado="EN_CONTEO"),
                name="una_sola_toma_en_conteo",
            ),
        ]
        verbose_name = "Toma de inventario"
        verbose_name_plural = "Tomas de inventario"

    def __str__(self):
        return f"Toma #{self.pk} ({self.fecha_inicio:%d/%m/%Y})"


class LecturaInventario(models.Model):
    """Cada escaneo es una fila: suma 1 unidad al producto."""

    toma = models.ForeignKey(
        TomaInventario, on_delete=models.CASCADE, related_name="lecturas",
    )
    # Nulo cuando el código escaneado no existe en el sistema.
    producto = models.ForeignKey(
        "Producto", on_delete=models.PROTECT,
        null=True, blank=True, related_name="lecturas_inventario",
    )
    codigo_leido = models.CharField(max_length=50)
    zona = models.CharField(max_length=40, blank=True, default="")
    fecha_hora = models.DateTimeField(default=timezone.now)
    usuario = models.ForeignKey(
        _settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="lecturas_inventario",
    )
    # Deshacer / recontar: la lectura se conserva para auditoría.
    anulada = models.BooleanField(default=False)

    class Meta:
        ordering = ["-fecha_hora", "-id"]
        indexes = [
            models.Index(fields=["toma", "producto"]),
        ]

    def __str__(self):
        return f"{self.codigo_leido} @ {self.fecha_hora:%H:%M:%S}"


class DetalleTomaInventario(models.Model):
    """
    Foto congelada al cerrar el conteo. Es la base del reporte de
    faltantes y sobrantes; no cambia aunque luego se registren
    más ventas o compras.
    """

    toma = models.ForeignKey(
        TomaInventario, on_delete=models.CASCADE, related_name="detalles",
    )
    producto = models.ForeignKey(
        "Producto", on_delete=models.PROTECT, related_name="detalles_toma",
    )
    stock_sistema = models.IntegerField(default=0)
    contado = models.IntegerField(default=0)
    vendido_tras_lectura = models.IntegerField(default=0)
    diferencia = models.IntegerField(default=0)
    costo_unitario = models.DecimalField(
        max_digits=10, decimal_places=4, default=0,
    )
    precio_venta = models.DecimalField(
        max_digits=10, decimal_places=2, default=0,
    )
    primera_lectura = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["producto__cod"]
        constraints = [
            models.UniqueConstraint(
                fields=["toma", "producto"], name="unique_producto_por_toma",
            ),
        ]

    @property
    def contado_neto(self):
        return self.contado - self.vendido_tras_lectura

    @property
    def valor_costo(self):
        return (Decimal(self.diferencia) * self.costo_unitario).quantize(
            Decimal("0.01")
        )

    @property
    def valor_venta(self):
        return Decimal(self.diferencia) * (self.precio_venta or Decimal("0"))

    @property
    def resultado(self):
        if self.diferencia < 0:
            return "FALTANTE"
        if self.diferencia > 0:
            return "SOBRANTE"
        return "OK"


class AjusteInventario(models.Model):
    """
    Documento de ajuste. Es una fuente del kardex (igual que una
    compra o un ticket), por eso sobrevive a cada recálculo.
    """

    class Estado(models.TextChoices):
        APROBADO = "APROBADO", "Aprobado"
        ANULADO = "ANULADO", "Anulado"

    toma = models.ForeignKey(
        TomaInventario, on_delete=models.PROTECT,
        null=True, blank=True, related_name="ajustes",
    )
    # Fecha del movimiento en el kardex (= cierre del conteo).
    fecha = models.DateTimeField(default=timezone.now)
    estado = models.CharField(
        max_length=10, choices=Estado.choices, default=Estado.APROBADO,
    )
    observacion = models.CharField(max_length=255, blank=True, default="")
    aprobado_por = models.ForeignKey(
        _settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="ajustes_aprobados",
    )
    fecha_aprobacion = models.DateTimeField(auto_now_add=True)
    anulado_por = models.ForeignKey(
        _settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="ajustes_anulados",
    )
    fecha_anulacion = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-fecha"]
        verbose_name = "Ajuste de inventario"
        verbose_name_plural = "Ajustes de inventario"

    def __str__(self):
        return f"Ajuste #{self.pk} ({self.fecha:%d/%m/%Y})"


class DetalleAjusteInventario(models.Model):

    class Motivo(models.TextChoices):
        PERDIDA = "PERDIDA", "Pérdida o robo"
        DANADO = "DANADO", "Dañado / dado de baja"
        ERROR_REGISTRO = "ERROR_REGISTRO", "Error de registro"
        VENTA_NO_REGISTRADA = "VENTA_NO_REGISTRADA", "Venta no registrada"
        COMPRA_NO_REGISTRADA = "COMPRA_NO_REGISTRADA", "Compra no registrada"
        OTRO = "OTRO", "Otro"

    ajuste = models.ForeignKey(
        AjusteInventario, on_delete=models.CASCADE, related_name="detalles",
    )
    producto = models.ForeignKey(
        "Producto", on_delete=models.PROTECT, related_name="ajustes_inventario",
    )
    # Positivo = sobrante (entra), negativo = faltante (sale).
    cantidad = models.IntegerField()
    costo_unitario = models.DecimalField(
        max_digits=10, decimal_places=4, default=0,
    )
    motivo = models.CharField(
        max_length=25, choices=Motivo.choices, default=Motivo.ERROR_REGISTRO,
    )

    class Meta:
        ordering = ["producto__cod"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(cantidad=0),
                name="ajuste_cantidad_distinta_de_cero",
            ),
        ]

    @property
    def valor(self):
        return (Decimal(abs(self.cantidad)) * self.costo_unitario).quantize(
            Decimal("0.01")
        )
