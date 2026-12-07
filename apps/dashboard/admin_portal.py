from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render


def _is_staff(user):
    return user.is_authenticated and user.is_active and user.is_staff


@login_required(login_url="admin_portal:login")
def dashboard(request):
    """Separate visual landing page for platform administrators."""
    if not _is_staff(request.user):
        raise PermissionDenied("Only administrators can access the admin portal.")
    return render(request, "admin_portal/dashboard.html")


def login(request):
    """Entry screen that sends administrators through Django's MFA-aware login."""
    if request.user.is_authenticated:
        if not _is_staff(request.user):
            raise PermissionDenied("Only administrators can access the admin portal.")
        return redirect("admin_portal:dashboard")
    return render(request, "admin_portal/login.html")


def signup(request):
    """Admin accounts are provisioned by an existing platform administrator."""
    return render(request, "admin_portal/signup.html")


@login_required(login_url="admin_portal:login")
def continue_to_admin(request):
    if not _is_staff(request.user):
        raise PermissionDenied("Only administrators can access the admin portal.")
    return redirect("admin:index")
