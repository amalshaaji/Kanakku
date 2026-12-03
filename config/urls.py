from allauth.account.decorators import secure_admin_login
from allauth.mfa.models import Authenticator
from apps.billing import standard
from apps.dashboard.views import home
from django.contrib import admin
from django.urls import include, path

admin.site.login = secure_admin_login(admin.site.login)
if admin.site.is_registered(Authenticator):
    admin.site.unregister(Authenticator)

urlpatterns = [
    path("api/create-order", standard.create_order, name="create-order"),
    path("api/verify-payment", standard.verify_payment, name="verify-payment"),
    path("admin/", admin.site.urls),
    path("accounts/", include("allauth.urls")),
    path("tenants/", include("apps.tenants.urls")),
    path("customers/", include("apps.customers.urls")),
    path("suppliers/", include("apps.purchasing.urls")),
    path("purchase-orders/", include("apps.purchasing.order_urls")),
    path("inventory/", include("apps.inventory.urls")),
    path("catalog/", include("apps.catalog.urls")),
    path("invoices/", include("apps.sales.urls")),
    path("payments/", include("apps.payments.urls")),
    path("reports/", include("apps.reports.urls")),
    path("health/", include("apps.health.urls")),
    path("dashboard/", include("apps.dashboard.urls")),
    path("billing/", include("apps.billing.urls")),
    path("", home, name="home"),
]
