from django.contrib.auth.decorators import user_passes_test
from django.shortcuts import redirect, render


def _is_staff(user):
    return user.is_authenticated and user.is_active and user.is_staff


@user_passes_test(_is_staff, login_url="admin_portal:login")
def dashboard(request):
    """Separate visual landing page for platform administrators."""
    return render(request, "admin_portal/dashboard.html")


def login(request):
    """Entry screen that sends administrators through Django's MFA-aware login."""
    return render(request, "admin_portal/login.html")


def signup(request):
    """Admin accounts are provisioned by an existing platform administrator."""
    return render(request, "admin_portal/signup.html")


def continue_to_admin(request):
    return redirect("admin:index")
