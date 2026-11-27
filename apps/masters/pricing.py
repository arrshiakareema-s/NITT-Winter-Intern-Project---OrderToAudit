"""
Server-side pricing resolution.

PriceList has no per-product lines in this design, so CustomerPrice is the
only override: an active CustomerPrice (price list active, and
effective_from <= on_date <= effective_to) wins; otherwise the product's
default_price. The server is authoritative — client-supplied prices are
ignored by create_order.
"""

from decimal import Decimal

from django.db.models import Q
from django.utils import timezone


def get_price(customer, product, on_date=None) -> Decimal:
    """Resolve the unit price for a customer and product on a date."""
    if on_date is None:
        on_date = timezone.now().date()

    override = (
        customer.custom_prices
        .select_related('price_list')
        .filter(
            product=product,
            price_list__is_active=True,
            price_list__effective_from__lte=on_date,
        )
        .filter(
            Q(price_list__effective_to__isnull=True)
            | Q(price_list__effective_to__gte=on_date),
        )
        .order_by('-price_list__effective_from')
        .first()
    )
    if override is not None:
        return override.price
    return product.default_price


def get_customer_price_map(customer, products, on_date=None) -> dict:
    """Return {product_id: price} for all given products for a customer."""
    return {p.id: get_price(customer, p, on_date) for p in products}
