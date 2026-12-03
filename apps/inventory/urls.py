from django.urls import path

from apps.inventory import views

app_name = "inventory"
urlpatterns = [
    path("", views.stock_list, name="stock"),
    path("warehouses/", views.warehouse_list, name="warehouses"),
    path("warehouses/new/", views.warehouse_edit, name="warehouse_create"),
    path(
        "warehouses/<uuid:warehouse_id>/edit/",
        views.warehouse_edit,
        name="warehouse_update",
    ),
    path("orders/<uuid:order_id>/receive/", views.receive, name="receive"),
    path("receipts/<uuid:receipt_id>/", views.receipt_detail, name="receipt_detail"),
    path(
        "receipts/<uuid:receipt_id>/reverse/",
        views.receipt_reverse,
        name="receipt_reverse",
    ),
    path("transfers/new/", views.transfer, name="transfer"),
    path(
        "transfers/<uuid:transfer_id>/", views.transfer_detail, name="transfer_detail"
    ),
    path("reorder/", views.reorder, name="reorder"),
    path("movements/", views.movement_list, name="movements"),
]
