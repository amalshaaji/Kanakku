from django.urls import path

from apps.sales import pos, shifts, views

app_name = "sales"
urlpatterns = [
    path("quick-sale/", pos.quick_sale, name="quick_sale"),
    path("quick-sale/shift/", shifts.shift_summary, name="shift_summary"),
    path("", views.invoice_list, name="list"),
    path("new/", views.invoice_edit, name="create"),
    path("settings/", views.invoice_settings, name="settings"),
    path("<uuid:invoice_id>/", views.invoice_detail, name="detail"),
    path("<uuid:invoice_id>/exchange/", views.exchange_review, name="exchange_review"),
    path("<uuid:invoice_id>/edit/", views.invoice_edit, name="update"),
    path("<uuid:invoice_id>/issue/", views.issue, name="issue"),
    path("<uuid:invoice_id>/pdf/", views.invoice_pdf, name="pdf"),
    path("<uuid:invoice_id>/share/", views.share_invoice, name="share"),
]
