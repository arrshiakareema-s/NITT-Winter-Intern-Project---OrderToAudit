"""
Inventory selectors: read-only queries for balances, WAC, etc.
"""

from decimal import Decimal
from django.db.models import Sum, F, DecimalField, ExpressionWrapper
from apps.inventory.models import StockMovement, Item, Batch
from apps.core.money import q3, q4


def get_stock_balance(item: Item, as_of_date=None) -> Decimal:
    """Get stock balance for an item from movements."""
    qs = StockMovement.objects.filter(item=item)
    if as_of_date:
        qs = qs.filter(date__lte=as_of_date)
    result = qs.aggregate(total=Sum('qty'))
    return q3(result['total'] or Decimal('0'))


def get_stock_value(item: Item, as_of_date=None) -> Decimal:
    """Get stock value for an item from movements."""
    qs = StockMovement.objects.filter(item=item)
    if as_of_date:
        qs = qs.filter(date__lte=as_of_date)
    result = qs.aggregate(total=Sum('value'))
    return result['total'] or Decimal('0')


def get_item_wac(item: Item, as_of_date=None) -> Decimal:
    """Get weighted average cost for an item."""
    from apps.core.money import divide_money_qty
    qty = get_stock_balance(item, as_of_date)
    if qty == 0:
        return Decimal('0')
    value = get_stock_value(item, as_of_date)
    return divide_money_qty(value, qty)


def get_stock_balance_by_batch(item: Item, batch: Batch = None) -> Decimal:
    """Get stock balance for an item, optionally filtered by batch."""
    qs = StockMovement.objects.filter(item=item)
    if batch:
        qs = qs.filter(batch=batch)
    result = qs.aggregate(total=Sum('qty'))
    return q3(result['total'] or Decimal('0'))


def get_available_to_promise(product) -> Decimal:
    """FG on hand - quantity on approved but undispatched orders."""
    from apps.sales.models import OrderLine, Order
    fg_balance = get_stock_balance(product.item)
    reserved = OrderLine.objects.filter(
        order__status__in=[Order.Status.APPROVED, Order.Status.INVOICED],
        product=product,
    ).aggregate(total=Sum('approved_qty'))['total'] or Decimal('0')
    return q3(fg_balance - reserved)


def get_stock_summary(as_of_date=None):
    """Get stock summary for all items grouped by type."""
    from apps.masters.models import Item
    items = Item.objects.filter(is_active=True).select_related('stock_uom')
    
    summary = []
    for item in items:
        balance = get_stock_balance(item, as_of_date)
        value = get_stock_value(item, as_of_date)
        wac = get_item_wac(item, as_of_date)
        summary.append({
            'item': item,
            'balance': balance,
            'value': value,
            'wac': wac,
            'reorder_level': item.reorder_level,
            'is_low': balance < item.reorder_level if item.reorder_level > 0 else False,
        })
    
    return summary


def get_stock_ledger(item: Item, from_date=None, to_date=None, batch: Batch = None):
    """Get stock ledger entries for an item with running balance."""
    qs = StockMovement.objects.filter(item=item).select_related('batch', 'created_by')
    if from_date:
        qs = qs.filter(date__gte=from_date)
    if to_date:
        qs = qs.filter(date__lte=to_date)
    if batch:
        qs = qs.filter(batch=batch)
    
    qs = qs.order_by('date', 'created_at', 'id')
    
    ledger = []
    running_balance = Decimal('0')
    running_value = Decimal('0')
    
    for mv in qs:
        running_balance += mv.qty
        running_value += mv.value
        ledger.append({
            'movement': mv,
            'running_balance': q3(running_balance),
            'running_value': q3(running_value),  # Using q3 for consistency
            'unit_cost': mv.unit_cost,
        })
    
    return ledger


def get_movements_for_source(source_type: str, source_id: str):
    """Get all movements for a source document."""
    return StockMovement.objects.filter(
        source_type=source_type,
        source_id=str(source_id)
    ).select_related('item', 'batch', 'created_by').order_by('date', 'created_at')