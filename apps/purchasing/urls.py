from django.urls import path

from apps.purchasing import views

app_name = "purchasing"

urlpatterns = [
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
