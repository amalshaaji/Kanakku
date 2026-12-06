from django.urls import path

from .custom import custom_dashboard
from .pilot_views import feedback_status, pilot_guide
from .views import dashboard

app_name = "dashboard"

urlpatterns = [
    path("", dashboard, name="index"),
    path("custom/", custom_dashboard, name="custom"),
    path("pilot/", pilot_guide, name="pilot"),
    path(
        "pilot/feedback/<uuid:feedback_id>/status/",
        feedback_status,
        name="feedback_status",
    ),
]
