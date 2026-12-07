from django.urls import path

from . import admin_portal

app_name = "admin_portal"

urlpatterns = [
    path("", admin_portal.dashboard, name="dashboard"),
    path("login/", admin_portal.login, name="login"),
    path("signup/", admin_portal.signup, name="signup"),
    path("continue/", admin_portal.continue_to_admin, name="continue"),
]
