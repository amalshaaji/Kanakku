from django.urls import path

from . import standard, views

app_name = "billing"
urlpatterns = [
    path("standard/", standard.checkout_page, name="standard"),
    path("start/", views.after_login, name="after_login"),
    path("choose/", views.choose, name="choose"),
    path("select/", views.save_selection, name="select"),
    path("review/", views.review, name="review"),
    path("", views.overview, name="overview"),
    path("checkout/", views.checkout, name="checkout"),
    path("webhooks/razorpay/", views.webhook, name="webhook"),
]
