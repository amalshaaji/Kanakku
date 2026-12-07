from django.urls import path

from apps.live.views import poll, presence, public_invoice, public_invoice_pdf

app_name = "live"
urlpatterns = [
    path("events/", poll, name="events"),
    path("presence/", presence, name="presence"),
    path("invoice/<uuid:token>/", public_invoice, name="public_invoice"),
    path("invoice/<uuid:token>/pdf/", public_invoice_pdf, name="public_invoice_pdf"),
]
