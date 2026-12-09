from django.urls import path
from core import views, views_dashboard, views_inventario
from django.contrib.auth import views as auth_views
urlpatterns = [
    path('', views.index, name='index'),
    path('ventas/registro/', views.registrar_venta, name='registrar_venta'),
    path('clientes/registro/', views.registrar_cliente, name='registrar_cliente'),
    path('crear-producto/', views.crear_producto, name='crear_producto'),
    path('compras/', views.lista_compras, name='lista_compras'),

    path('editar-producto/<int:pk>/', views.editar_producto, name='editar_producto'),
    path('eliminar-producto/<int:pk>/', views.eliminar_producto, name='eliminar_producto'),
    

    #path('buscar-producto/', views.buscar_producto, name='buscar_producto'),

    path('buscar-codigos/', views.buscar_codigos, name='buscar_codigos'),

    path('producto-por-codigo/', views.detalle_producto_por_codigo, name='producto_por_codigo'),

    path('ticket-pdf/', views.generar_ticket_pdf, name='ticket_pdf'),
    #path('ticket-pdf/', views.ticket_pdf, name='ticket_pdf'),

    path('guardar-ticket/', views.guardar_ticket, name='guardar_ticket'),  # NUEVO

    #path('api/consulta-dni/', views.consulta_dni, name='consulta_dni'),


    path('compras/nueva/', views.registrar_compra, name='registrar_compra'),
    path('proveedores/nuevo/', views.crear_proveedor, name='crear_proveedor'),
    

    path('compras/', views.lista_compras, name='lista_compras'),
    path('compras/<int:compra_id>/editar/', views.editar_compra, name='editar_compra'),
    path('compras/<int:compra_id>/eliminar/', views.eliminar_compra, name='eliminar_compra'),

    # DetalleCompra
    path('compras/detalles/', views.lista_detalles_compra, name='lista_detalles_compra'),
    path('compras/detalles/<int:detalle_id>/editar/', views.editar_detalle_compra, name='editar_detalle_compra'),
    path('compras/detalles/<int:detalle_id>/eliminar/', views.eliminar_detalle_compra, name='eliminar_detalle_compra'),

    
    path('clientes/buscar_por_dni/', views.buscar_clientes_por_dni, name='buscar_clientes_por_dni'),
# Lista / editar / eliminar / historial (lo de antes)
    path('clientes/', views.lista_clientes, name='lista_clientes'),
    path('clientes/nuevo/', views.crear_cliente, name='crear_cliente'),
    path('clientes/<int:cliente_id>/editar/', views.editar_cliente, name='editar_cliente'),
    path('clientes/<int:cliente_id>/eliminar/', views.eliminar_cliente, name='eliminar_cliente'),
    path('clientes/<int:cliente_id>/historial/', views.cliente_historial, name='cliente_historial'),
    path(
        'clientes/<int:cliente_id>/historial/',
        views.cliente_historial,
        name='cliente_historial'
    ),

    path(
        'clientes/<int:cliente_id>/medida/<int:medida_id>/editar/',
        views.editar_medida_vista,
        name='editar_medida_vista'
    ),

    path(
        'clientes/<int:cliente_id>/medida/<int:medida_id>/eliminar/',
        views.eliminar_medida_vista,
        name='eliminar_medida_vista'
    ),
    path('clientes/consulta_dni/', views.consulta_dni, name='consulta_dni'),

    path('buscar-clientes/', views.buscar_clientes, name='buscar_clientes'),

    path('clientes/ultima_medida/', views.ultima_medida_cliente, name='ultima_medida_cliente'),

    path("buscar-medidas/", views.buscar_medidas, name="buscar_medidas"),
    path("api/medidas/<int:medida_id>/", views.medida_detalle, name="medida_detalle"),
    path("ultimas-medidas/", views.ultimas_medidas, name="ultimas_medidas"),

    path("ticket/<int:numero>/detalle/", views.ticket_detalle, name="ticket_detalle"),

    path("ticket/imprimir/", views.imprimir_ticket_pdf, name="imprimir_ticket_pdf"),

    path("kardex/", views.kardex_resumen, name="kardex_resumen"),
    path("kardex/<int:producto_id>/", views.kardex_detalle, name="kardex_detalle"),

    # Toma de inventario con lectora y ajustes
    path("inventario/", views_inventario.tomas_lista, name="tomas_lista"),
    path("inventario/nueva/", views_inventario.toma_nueva, name="toma_nueva"),
    path("inventario/faltantes-recurrentes/", views_inventario.faltantes_recurrentes, name="faltantes_recurrentes"),
    path("inventario/costos/", views_inventario.costos_monturas, name="costos_monturas"),
    path("inventario/ventas-sin-codigo/", views_inventario.ventas_sin_codigo, name="ventas_sin_codigo"),
    path("inventario/<int:toma_id>/escanear/", views_inventario.toma_escanear, name="toma_escanear"),
    path("inventario/<int:toma_id>/lectura/", views_inventario.api_toma_lectura, name="api_toma_lectura"),
    path("inventario/<int:toma_id>/deshacer/", views_inventario.api_toma_deshacer, name="api_toma_deshacer"),
    path("inventario/<int:toma_id>/avance/", views_inventario.toma_avance, name="toma_avance"),
    path("inventario/<int:toma_id>/recontar/<int:producto_id>/", views_inventario.toma_recontar, name="toma_recontar"),
    path("inventario/<int:toma_id>/cerrar/", views_inventario.toma_cerrar, name="toma_cerrar"),
    path("inventario/<int:toma_id>/reabrir/", views_inventario.toma_reabrir, name="toma_reabrir"),
    path("inventario/<int:toma_id>/anular/", views_inventario.toma_anular, name="toma_anular"),
    path("inventario/<int:toma_id>/reporte/", views_inventario.toma_reporte, name="toma_reporte"),
    path("inventario/<int:toma_id>/aprobar/", views_inventario.toma_aprobar_ajuste, name="toma_aprobar_ajuste"),
    path("inventario/<int:toma_id>/excel/", views_inventario.toma_exportar_excel, name="toma_exportar_excel"),
    path("inventario/ajuste/<int:ajuste_id>/anular/", views_inventario.ajuste_anular, name="ajuste_anular"),

    path("caja/<str:fecha>/cobrar-saldo/<int:ticket_id>/", views.caja_cobrar_saldo, name="caja_cobrar_saldo"),

# Caja
    path("caja/", views.caja_hoy, name="caja_hoy"),
    path("caja/<str:fecha>/", views.caja_detalle, name="caja_detalle"),
    path("caja/<str:fecha>/importar-ventas/", views.caja_importar_ventas, name="caja_importar_ventas"),
    path("caja/<str:fecha>/agregar/", views.caja_agregar_movimiento, name="caja_agregar_movimiento"),

# Saldos
    path("saldos/", views.saldos_pendientes, name="saldos_pendientes"),
    path("tickets/<int:ticket_id>/registrar-pago/", views.registrar_pago_ticket, name="registrar_pago_ticket"),


    path("caja/<str:fecha>/cerrar/", views.caja_cerrar, name="caja_cerrar"),
# Reabrir caja    
    path("caja/<str:fecha>/reabrir/", views.caja_reabrir, name="caja_reabrir"),

# Imprimir caja  

    path("caja/<str:fecha>/reporte-pdf/", views.caja_reporte_pdf, name="caja_reporte_pdf"),

# TV en tiempo real
    path("tv/ordenes/", views.tv_ordenes, name="tv_ordenes"),
    path("api/tv/ordenes/", views.tv_ordenes_data, name="tv_ordenes_data"),
    path("orden/<int:ticket_id>/estado/", views.actualizar_estado_orden, name="actualizar_estado_orden"),

    path("operador/ordenes/", views.operador_ordenes, name="operador_ordenes"),
    path("operador/orden/<int:ticket_id>/cambiar/", views.operador_cambiar_estado, name="operador_cambiar_estado"),


    # ... tus otras urls

    path("dashboard/", views_dashboard.dashboard, name="dashboard"),
    path("dashboard/data/", views_dashboard.dashboard_data, name="dashboard_data"),

    path("logout/", auth_views.LogoutView.as_view(), name="logout"),

    path("receta/<int:medida_id>/pdf/", views.receta_pdf, name="receta_pdf"),
    
    path("ventas/", views.lista_ventas, name="lista_ventas"),
    path("ventas/<int:pk>/editar/", views.editar_venta, name="editar_venta"),
    path("ventas/<int:pk>/eliminar/", views.eliminar_venta, name="eliminar_venta"),
    path("ventas/recibo/<int:ticket_id>/eliminar/", views.eliminar_recibo, name="eliminar_recibo"),
    path("ventas/recibo/<int:ticket_id>/anular/", views.anular_venta, name="anular_venta"),
    
    
    path("caja/movimiento/<int:id>/eliminar/", views.eliminar_movimiento, name="eliminar_movimiento"),
    
    path("productos/buscar-codigo/", views.buscar_producto_codigo, name="buscar_producto_codigo"),

    #path("suscribir-waba/", views.suscribir_waba, name="suscribir_waba"),

    path("seguimiento-whatsapp/", views.seguimiento_whatsapp, name="seguimiento_whatsapp"),

    path("seguimiento-whatsapp/encuesta/<int:orden_id>/", views.enviar_encuesta_manual, name="enviar_encuesta_manual"),

    path("seguimiento-whatsapp/control-menor/<int:orden_id>/", views.enviar_control_menor_manual, name="enviar_control_menor_manual"),

    path("seguimiento-whatsapp/renovacion/<int:cliente_id>/", views.enviar_renovacion_manual, name="enviar_renovacion_manual"),

    path("seguimiento-whatsapp/eliminar-encuesta/<int:orden_id>/", views.eliminar_encuesta_manual, name="eliminar_encuesta_manual"),
    path("seguimiento-whatsapp/eliminar-control-menor/<int:orden_id>/", views.eliminar_control_menor_manual, name="eliminar_control_menor_manual"),
    path("seguimiento-whatsapp/eliminar-renovacion/<int:cliente_id>/", views.eliminar_renovacion_manual, name="eliminar_renovacion_manual"),

    path("clientes/buscar-por-nombre/", views.buscar_clientes_por_nombre, name="buscar_clientes_por_nombre"),

    path(
        "seguimiento-whatsapp/excluir/<int:cliente_id>/",
        views.excluir_cliente_reactivacion,
        name="excluir_cliente_reactivacion",
    ),

    path(
        "seguimiento-whatsapp/enviar-reactivacion/<int:cliente_id>/",
        views.enviar_reactivacion_whatsapp,
        name="enviar_reactivacion_whatsapp",
    ),    

]