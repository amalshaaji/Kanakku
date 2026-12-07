from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.contrib import messages

from .forms import AdminStaffSignupForm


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


@login_required(login_url="admin_portal:login")
def signup(request):
    """Allow an authenticated platform superuser to provision staff access."""
    if not _is_staff(request.user) or not request.user.is_superuser:
        raise PermissionDenied("Only a platform superuser can create admin accounts.")
    form = AdminStaffSignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save(request=request, actor=request.user)
        messages.success(
            request,
            "Staff account created. The new administrator must verify their email and set up two-factor authentication.",
        )
        return redirect("admin_portal:signup")
    return render(request, "admin_portal/signup.html", {"form": form})


@login_required(login_url="admin_portal:login")
def continue_to_admin(request):
    if not _is_staff(request.user):
        raise PermissionDenied("Only administrators can access the admin portal.")
    return redirect("admin:index")
