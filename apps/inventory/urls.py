from django.urls import path

from apps.inventory import dispatch_views, views

app_name = "inventory"
urlpatterns = [
    path("", views.stock_list, name="stock"),
    path("batches/", views.batch_register, name="batch_register"),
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
    path("dispatches/", dispatch_views.dispatch_list, name="dispatches"),
    path(
        "invoices/<uuid:invoice_id>/dispatch/",
        dispatch_views.dispatch_create,
        name="dispatch_create",
    ),
    path(
        "dispatches/<uuid:dispatch_id>/",
        dispatch_views.dispatch_detail,
        name="dispatch_detail",
    ),
    path(
        "dispatches/<uuid:dispatch_id>/reverse/",
        dispatch_views.dispatch_reverse,
        name="dispatch_reverse",
    ),
    path("opening/new/", views.adjustment_create, {"kind": "opening"}, name="opening"),
    path(
        "stocktakes/new/",
        views.adjustment_create,
        {"kind": "stocktake"},
        name="stocktake",
    ),
    path("adjustments/", views.adjustment_list, name="adjustments"),
    path(
        "adjustments/<uuid:adjustment_id>/",
        views.adjustment_detail,
        name="adjustment_detail",
    ),
]
