from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from apps.catalog.models import CatalogItem
from apps.catalog.permissions import tenant_permission_required
from apps.catalog.services import set_storefront_publication
from apps.tenants.models import Tenant


def public_products(shop):
    return CatalogItem.objects.filter(
        tenant=shop,
        active=True,
        storefront_published=True,
        kind=CatalogItem.Kind.PRODUCT,
        price__isnull=False,
    )


@require_GET
def public_store(request, shop_slug):
    shop = get_object_or_404(Tenant, slug=shop_slug, status=Tenant.Status.ACTIVE)
    products = public_products(shop).only(
        "name", "description", "price", "unit", "size", "colour"
    )
    if not products.exists():
        raise Http404
    return render(
        request,
        "catalog/storefront.html",
        {
            "shop": shop,
            "page_obj": Paginator(products, 24).get_page(request.GET.get("page")),
        },
    )


@login_required
@tenant_permission_required("catalog.manage")
@require_POST
def publish(request, item_id):
    action = request.POST.get("action")
    if action not in {"publish", "unpublish"}:
        raise Http404
    try:
        set_storefront_publication(
            tenant=request.tenant,
            actor=request.user,
            item_id=item_id,
            published=action == "publish",
            correlation_id=request.request_id,
        )
    except CatalogItem.DoesNotExist as error:
        raise Http404 from error
    except ValidationError as error:
        messages.error(request, error.messages[0])
    else:
        messages.success(request, "Storefront publication updated.")
    return redirect("catalog:detail", item_id=item_id)
