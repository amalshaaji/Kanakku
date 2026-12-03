from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from unfold.admin import ModelAdmin

from apps.billing.models import BillingPlan
from apps.billing.plans import provision_plan, publish_plan
from apps.billing.provider import BillingUnavailable


@admin.register(BillingPlan)
class BillingPlanAdmin(ModelAdmin):
    list_display = (
        "name",
        "mode",
        "monthly_price",
        "billing_cycles",
        "monthly_invoice_limit",
        "internal_user_limit",
        "owner_admin_only",
        "visible",
        "published",
        "razorpay_plan_id",
    )
    list_filter = ("mode", "visible", "published")
    search_fields = ("name", "code", "razorpay_plan_id")
    readonly_fields = tuple(field.name for field in BillingPlan._meta.fields)
    actions = ("create_provider_plan", "publish_provider_plan")

    def has_module_permission(self, request):
        return (
            request.user.is_active
            and request.user.is_staff
            and request.user.is_superuser
        )

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_change_permission(self, request, obj=None):
        # Fields are read-only; change permission enables reviewed admin actions.
        return self.has_module_permission(request)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def _run_single_action(self, request, queryset, handler):
        if queryset.count() != 1:
            self.message_user(request, "Select exactly one plan.", messages.ERROR)
            return
        try:
            handler(plan_id=queryset.get().pk, actor=request.user)
        except (ValidationError, PermissionDenied, BillingUnavailable):
            self.message_user(
                request,
                "Plan action failed. Check configuration and any earlier "
                "provider attempt before retrying; uncertain attempts need recovery.",
                messages.ERROR,
            )
            return
        self.message_user(request, "Plan action completed.", messages.SUCCESS)

    @admin.action(description="Create the selected monthly plan in Razorpay")
    def create_provider_plan(self, request, queryset):
        self._run_single_action(request, queryset, provision_plan)

    @admin.action(description="Verify and publish the selected Razorpay plan")
    def publish_provider_plan(self, request, queryset):
        self._run_single_action(request, queryset, publish_plan)
