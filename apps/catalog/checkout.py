import uuid
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.catalog.cod import CODForm
from apps.catalog.fulfilment import FulfilmentForm, WarehouseForm
from apps.catalog.models import StorefrontOrder, StorefrontOrderLine
from apps.catalog.permissions import tenant_permission_required
from apps.catalog.storefront import public_products
from apps.catalog.tracking import ShipmentForm, tracking_path
from apps.sales.forms import StyledForm
from apps.tenants.models import Tenant
from apps.tenants.permissions import membership_has_permission

CHECKOUT_SALT = "catalog.storefront.checkout"
MAX_LINES = 30


class QuantityForm(forms.Form):
    quantity = forms.IntegerField(min_value=0, max_value=99)


class CheckoutForm(StyledForm):
    name = forms.CharField(max_length=160)
    email = forms.EmailField()
    phone = forms.CharField(max_length=32)
    address = forms.CharField(
        label="Delivery address", max_length=1000, widget=forms.Textarea
    )
    checkout = forms.CharField(widget=forms.HiddenInput, max_length=4096)


def cart_key(shop):
    return f"storefront_cart_{shop.pk}"


def cart_for(request, shop):
    return request.session.get(cart_key(shop), {"items": {}, "order_id": None})


def active_shop(shop_slug):
    return get_object_or_404(Tenant, slug=shop_slug, status=Tenant.Status.ACTIVE)


def cart_lines(shop, cart, *, lock=False):
    products = public_products(shop).filter(pk__in=cart["items"])
    if lock:
        products = products.select_for_update().order_by("pk")
    items = {str(item.pk): item for item in products}
    return [
        (items.get(item_id), item_id, quantity)
        for item_id, quantity in cart["items"].items()
    ]


def snapshot(shop, cart, lines):
    return {
        "shop": str(shop.pk),
        "order": cart["order_id"],
        "currency": shop.currency,
        "items": sorted(
            [item_id, quantity, str(item.price) if item else None]
            for item, item_id, quantity in lines
        ),
    }


@require_POST
def change_cart(request, shop_slug, item_id):
    shop = active_shop(shop_slug)
    cart = cart_for(request, shop)
    items = cart["items"]
    key = str(item_id)
    form = QuantityForm(request.POST)
    action = request.POST.get("action")
    if action == "remove":
        quantity = 0
    elif action == "add":
        quantity = items.get(key, 0) + 1
    elif action == "update" and form.is_valid():
        quantity = form.cleaned_data["quantity"]
    else:
        messages.error(request, "Enter a quantity between 0 and 99.")
        return redirect("storefront_cart", shop_slug=shop.slug)
    if quantity:
        get_object_or_404(public_products(shop), pk=item_id)
        if quantity > 99 or (key not in items and len(items) >= MAX_LINES):
            messages.error(
                request, "A cart can hold up to 30 products and 99 units each."
            )
            return redirect("storefront_cart", shop_slug=shop.slug)
        items[key] = quantity
    else:
        items.pop(key, None)
    request.session[cart_key(shop)] = {"items": items, "order_id": str(uuid.uuid4())}
    return redirect("storefront_cart", shop_slug=shop.slug)


@never_cache
@require_http_methods(["GET", "POST"])
def checkout(request, shop_slug):
    shop = active_shop(shop_slug)
    cart = cart_for(request, shop)
    form = CheckoutForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            review = signing.loads(form.cleaned_data["checkout"], salt=CHECKOUT_SALT)
        except signing.BadSignature:
            form.add_error(None, "Review your cart before placing the order.")
        else:
            order = place_order(shop, cart, review, form)
            if order:
                if cart["order_id"] == str(order.pk):
                    request.session.pop(cart_key(shop), None)
                return render(
                    request,
                    "catalog/order_received.html",
                    {
                        "shop": shop,
                        "order": order,
                        "tracking_path": tracking_path(order),
                    },
                )

    lines = cart_lines(shop, cart)
    available = bool(lines) and all(item for item, _, _ in lines)
    token = (
        signing.dumps(snapshot(shop, cart, lines), salt=CHECKOUT_SALT)
        if available
        else ""
    )
    return render(
        request,
        "catalog/cart.html",
        {
            "shop": shop,
            "lines": lines,
            "available": available,
            "form": form,
            "token": token,
            "subtotal": sum(
                (item.price * qty for item, _, qty in lines if item), Decimal(0)
            ),
        },
    )


@transaction.atomic
def place_order(shop, cart, review, form):
    shop = get_object_or_404(
        Tenant.objects.select_for_update(), pk=shop.pk, status=Tenant.Status.ACTIVE
    )
    if review["shop"] == str(shop.pk) and review["order"]:
        existing = StorefrontOrder.objects.filter(
            tenant=shop, pk=review["order"]
        ).first()
        if existing:
            return existing
    lines = cart_lines(shop, cart, lock=True)
    if (
        not lines
        or not all(item for item, _, _ in lines)
        or review != snapshot(shop, cart, lines)
    ):
        form.add_error(
            None,
            "Your cart changed. Review the latest products and prices "
            "before submitting again.",
        )
        return None

    order = StorefrontOrder.objects.create(
        pk=cart["order_id"],
        tenant=shop,
        currency=shop.currency,
        subtotal=sum(item.price * quantity for item, _, quantity in lines),
        **{
            field: form.cleaned_data[field]
            for field in ("name", "email", "phone", "address")
        },
    )
    StorefrontOrderLine.objects.bulk_create(
        [
            StorefrontOrderLine(
                order=order,
                item=item,
                name=item.name,
                size=item.size,
                colour=item.colour,
                unit=item.unit,
                quantity=quantity,
                unit_price=item.price,
            )
            for item, _, quantity in lines
        ]
    )
    return order


@login_required
@tenant_permission_required("invoices.manage")
@never_cache
@require_GET
def order_queue(request, order_id=None):
    orders = StorefrontOrder.objects.filter(tenant=request.tenant).select_related(
        "warehouse", "dispatch__reversal", "dispatch__shipment__cod"
    )
    if order_id:
        order = get_object_or_404(orders.prefetch_related("lines"), pk=order_id)
        shipment = getattr(order.dispatch, "shipment", None)
        cod = getattr(shipment, "cod", None)
        cod_initial = (
            {field: getattr(cod, field) for field in CODForm.base_fields} if cod else {}
        )
        return render(
            request,
            "catalog/order_detail.html",
            {
                "order": order,
                "cod": cod,
                "cod_form": CODForm(initial=cod_initial) if shipment else None,
                "can_fulfil": membership_has_permission(
                    request.tenant_membership, "inventory.manage"
                ),
                "warehouse_form": WarehouseForm(tenant=request.tenant),
                "fulfilment_form": FulfilmentForm(),
                "tracking_url": request.build_absolute_uri(tracking_path(order)),
                "shipment_form": ShipmentForm(
                    shipment=getattr(order.dispatch, "shipment", None),
                    reversed_dispatch=order.dispatch_id
                    and hasattr(order.dispatch, "reversal"),
                )
                if order.dispatch_id
                else None,
            },
        )
    return render(
        request,
        "catalog/order_queue.html",
        {
            "page_obj": Paginator(orders, 25).get_page(request.GET.get("page")),
        },
    )
