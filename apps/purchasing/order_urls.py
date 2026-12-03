from django.urls import path

from apps.purchasing import order_views

app_name = "purchase_orders"
urlpatterns = [
    path("", order_views.order_list, name="list"),
    path("new/", order_views.order_edit, name="create"),
    path("<uuid:order_id>/", order_views.order_detail, name="detail"),
    path("<uuid:order_id>/edit/", order_views.order_edit, name="update"),
    path(
        "<uuid:order_id>/issue/",
        order_views.order_action,
        {"action": "issue"},
        name="issue",
    ),
    path(
        "<uuid:order_id>/cancel/",
        order_views.order_action,
        {"action": "cancel"},
        name="cancel",
    ),
]
