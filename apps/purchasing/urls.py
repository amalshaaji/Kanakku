from django.urls import path

from apps.purchasing import payables, views

app_name = "purchasing"

urlpatterns = [
    path("bills/", payables.bill_list, name="bills"),
    path("bills/new/", payables.bill_create, name="bill_create"),
    path("bills/<uuid:bill_id>/", payables.bill_detail, name="bill_detail"),
    path("", views.supplier_list, name="list"),
    path("new/", views.supplier_create, name="create"),
    path("<uuid:supplier_id>/", views.supplier_detail, name="detail"),
    path("<uuid:supplier_id>/edit/", views.supplier_update, name="update"),
    path(
        "<uuid:supplier_id>/status/<str:status>/",
        views.supplier_set_status,
        name="set_status",
    ),
]
