"""
Production planning from pending orders.

"To fulfil today's orders, make N batches": for every product, open demand
(orders waiting for approval or on hold, plus approved/invoiced quantities
not yet dispatched) is compared with sellable finished-goods stock and the
output already expected from planned / in-progress runs. The gap is rounded
UP to whole BOM batches, and the raw/packaging requirement of those batches
is checked against stock so purchasing knows what to buy first.
"""

from decimal import Decimal, ROUND_CEILING

from django.db.models import Sum

from apps.core.money import q3


def _open_demand(product) -> Decimal:
    from apps.sales.models import Order, OrderLine
    demand = Decimal('0')
    # Not yet approved: the full ordered quantity (cartons converted)
    for line in OrderLine.objects.filter(
        product=product, order__status__in=[Order.Status.SUBMITTED, Order.Status.ON_HOLD],
    ).select_related('product'):
        demand += line.qty_in_packets
    # Approved or invoiced but not dispatched: the approved quantity
    demand += OrderLine.objects.filter(
        product=product, order__status__in=[Order.Status.APPROVED, Order.Status.INVOICED],
    ).aggregate(t=Sum('approved_qty'))['t'] or Decimal('0')
    return q3(demand)


def _in_pipeline(product) -> Decimal:
    from apps.production.models import ProductionRun
    return q3(ProductionRun.objects.filter(
        product=product,
        status__in=[ProductionRun.Status.PLANNED, ProductionRun.Status.IN_PROGRESS],
    ).aggregate(t=Sum('expected_output'))['t'] or Decimal('0'))


def get_production_plan() -> list:
    """One row per active product that has an active BOM."""
    from apps.inventory.selectors import get_sellable_balance
    from apps.masters.models import Product

    plan = []
    for product in Product.objects.filter(is_active=True).select_related('item'):
        bom = product.boms.filter(is_active=True).order_by('-version').first()
        if bom is None or bom.expected_yield <= 0:
            continue
        demand = _open_demand(product)
        on_hand = get_sellable_balance(product.item)
        pipeline = _in_pipeline(product)
        shortfall = max(q3(demand - on_hand - pipeline), Decimal('0'))
        batches = (shortfall / bom.expected_yield).to_integral_value(rounding=ROUND_CEILING)
        plan.append({
            'product': product,
            'bom': bom,
            'demand': demand,
            'on_hand': on_hand,
            'pipeline': pipeline,
            'shortfall': shortfall,
            'batches': batches,
            'planned_output': q3(batches * bom.expected_yield),
            'surplus_after': q3(on_hand + pipeline + batches * bom.expected_yield - demand),
        })
    return plan


def get_material_requirements(plan: list = None) -> list:
    """
    Raw and packaging needed for the batches in ``plan`` (stock units),
    against current stock. One row per item.
    """
    from apps.inventory.selectors import get_stock_balance

    if plan is None:
        plan = get_production_plan()
    needs = {}
    for row in plan:
        if row['batches'] <= 0:
            continue
        for line in row['bom'].lines.select_related('item__stock_uom', 'uom'):
            entry = needs.setdefault(line.item.id, {'item': line.item, 'required': Decimal('0')})
            entry['required'] += line.get_planned_qty(row['batches'])
    result = []
    for entry in needs.values():
        on_hand = get_stock_balance(entry['item'])
        required = q3(entry['required'])
        result.append({
            'item': entry['item'],
            'required': required,
            'on_hand': on_hand,
            'shortage': max(q3(required - on_hand), Decimal('0')),
        })
    result.sort(key=lambda r: (r['item'].type, r['item'].code))
    return result
