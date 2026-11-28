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


def get_batch_balances(item: Item, as_of_date=None) -> list:
    """
    Positive per-batch balances for an item, in FEFO order.

    Stock posted without a batch (opening stock carried forward, or items
    that do not track batches) is returned as a single ``batch=None`` bucket
    and is picked first: it is the oldest stock and carries no expiry.
    Batches follow by expiry date, then batch number.
    """
    qs = StockMovement.objects.filter(item=item)
    if as_of_date:
        qs = qs.filter(date__lte=as_of_date)
    rows = qs.values('batch_id').annotate(total=Sum('qty'))
    totals = {r['batch_id']: q3(r['total'] or 0) for r in rows}

    result = []
    if totals.get(None, Decimal('0')) > 0:
        result.append({'batch': None, 'qty': totals[None], 'expired': False})
    batch_ids = [bid for bid, qty in totals.items() if bid is not None and qty > 0]
    for batch in Batch.objects.filter(id__in=batch_ids).order_by('expiry_date', 'batch_no', 'id'):
        expired = as_of_date is not None and batch.expiry_date < as_of_date
        result.append({'batch': batch, 'qty': totals[batch.id], 'expired': expired})
    return result


def get_expired_balance(item: Item, as_of_date=None) -> Decimal:
    """Quantity sitting in batches whose expiry date has passed."""
    from django.utils import timezone
    on = as_of_date or timezone.now().date()
    return q3(sum(
        (b['qty'] for b in get_batch_balances(item, on)
         if b['batch'] is not None and b['batch'].expiry_date < on),
        Decimal('0'),
    ))


def get_sellable_balance(item: Item, as_of_date=None) -> Decimal:
    """On-hand quantity that may be dispatched: total minus expired batches."""
    balance = get_stock_balance(item, as_of_date)
    if not item.track_batch:
        return balance
    return q3(balance - get_expired_balance(item, as_of_date))


def get_batch_stock_report(as_of_date=None, near_expiry_days: int = 7) -> list:
    """Batch-wise stock with expiry status for every batch-tracked item."""
    from django.utils import timezone
    on = as_of_date or timezone.now().date()
    rows = []
    for item in Item.objects.filter(track_batch=True, is_active=True).order_by('code'):
        for b in get_batch_balances(item, on):
            batch = b['batch']
            if batch is None:
                rows.append({'item': item, 'batch': None, 'qty': b['qty'],
                             'days_left': None, 'status': 'NO BATCH'})
                continue
            days_left = (batch.expiry_date - on).days
            if days_left < 0:
                status = 'EXPIRED'
            elif days_left <= near_expiry_days:
                status = 'NEAR EXPIRY'
            else:
                status = 'OK'
            rows.append({'item': item, 'batch': batch, 'qty': b['qty'],
                         'days_left': days_left, 'status': status})
    return rows


def get_available_to_promise(product) -> Decimal:
    """Sellable FG on hand (expired batches excluded) - approved undispatched qty."""
    from apps.sales.models import OrderLine, Order
    fg_balance = get_sellable_balance(product.item)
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
            'running_value': running_value,  # money: sum of q2 values, exact
            'unit_cost': mv.unit_cost,
        })
    
    return ledger


def get_movements_for_source(source_type: str, source_id: str):
    """Get all movements for a source document."""
    return StockMovement.objects.filter(
        source_type=source_type,
        source_id=str(source_id)
    ).select_related('item', 'batch', 'created_by').order_by('date', 'created_at')