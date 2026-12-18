from django.urls import path

from apps.catalog import checkout, cod, fulfilment, storefront, tracking, views

app_name = "catalog"

urlpatterns = [
    path(
        "orders/<uuid:order_id>/tracking/",
        tracking.update_tracking,
        name="order_tracking_update",
    ),
    path("orders/<uuid:order_id>/cod/", cod.update_cod, name="order_cod_update"),
    path("orders/", checkout.order_queue, name="order_queue"),
    path(
        "orders/<uuid:order_id>/action/", fulfilment.order_action, name="order_action"
    ),
    path("orders/<uuid:order_id>/", checkout.order_queue, name="order_detail"),
    path("<uuid:item_id>/storefront/", storefront.publish, name="publish"),
    path("", views.item_list, name="list"),
    path("new/", views.item_create, name="create"),
    path("<uuid:item_id>/", views.item_detail, name="detail"),
    path("<uuid:item_id>/barcode/", views.barcode_label, name="barcode_label"),
    path("<uuid:parent_id>/variants/new/", views.item_create, name="variant_create"),
    path("<uuid:item_id>/edit/", views.item_update, name="update"),
    path(
        "<uuid:item_id>/active/<str:active>/", views.item_set_active, name="set_active"
    ),
]
