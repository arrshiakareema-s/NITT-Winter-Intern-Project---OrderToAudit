"""
Inventory services: posting stock movements, opening stock, adjustments.
All stock changes go through here - views never write to ledger directly.
"""

from decimal import Decimal
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from apps.inventory.models import StockMovement, Batch, Item
from apps.core.models import log_audit, Setting
from apps.core.money import q2, q3, q4, multiply_qty_rate, divide_money_qty


class InsufficientStockError(Exception):
    """Raised when stock would go negative."""
    pass


@transaction.atomic
def post_movement(
    item: Item,
    date,
    qty: Decimal,
    value: Decimal,
    movement_type: str,
    source_type: str,
    source_id: str,
    user,
    batch: Batch = None,
    reversal_of: StockMovement = None,
    notes: str = '',
) -> StockMovement:
    """
    Core function to post a stock movement.
    Validates stock won't go negative for issues.
    """
    from apps.inventory.selectors import get_stock_balance
    
    qty = q3(qty)
    value = q2(value)
    
    # Check for negative stock on issues
    if qty < 0:
        # Lock the item row: a no-op on SQLite, a real lock on PostgreSQL
        # so two concurrent users cannot oversell the same item.
        Item.objects.select_for_update().get(pk=item.pk)
        # The CURRENT balance must stay non-negative ...
        current_balance = get_stock_balance(item)
        if current_balance + qty < 0:
            raise InsufficientStockError(
                f"Insufficient stock for {item.code}: {current_balance} available now, "
                f"trying to issue {abs(qty)}"
            )
        # ... and the balance as of the posting date must too, so a
        # backdated issue cannot push any later balance negative.
        balance_at_date = get_stock_balance(item, as_of_date=date)
        if balance_at_date + qty < 0:
            raise InsufficientStockError(
                f"Insufficient stock for {item.code} as of {date}: "
                f"{balance_at_date} available, trying to issue {abs(qty)}"
            )
        # A batch-tagged issue must not overdraw its own batch.
        if batch is not None:
            from apps.inventory.selectors import get_stock_balance_by_batch
            batch_balance = get_stock_balance_by_batch(item, batch)
            if batch_balance + qty < 0:
                raise InsufficientStockError(
                    f"Insufficient stock in batch {batch.batch_no} of {item.code}: "
                    f"{batch_balance} available, trying to issue {abs(qty)}"
                )
    
    movement = StockMovement.objects.create(
        item=item,
        date=date,
        qty=qty,
        value=value,
        movement_type=movement_type,
        source_type=source_type,
        source_id=str(source_id),
        batch=batch,
        reversal_of=reversal_of,
        created_by=user,
        notes=notes,
    )
    
    log_audit(user, 'StockMovement', movement.id, 'CREATE', after={
        'item': item.code,
        'qty': str(qty),
        'value': str(value),
        'type': movement_type,
        'source': f"{source_type}:{source_id}",
    })
    
    return movement


@transaction.atomic
def post_opening_stock(item: Item, qty: Decimal, rate: Decimal, user, date=None, notes: str = '') -> StockMovement:
    """Post opening stock for an item."""
    if date is None:
        date = timezone.now().date()
    qty = q3(qty)
    rate = q4(rate)
    value = multiply_qty_rate(qty, rate)
    return post_movement(
        item=item,
        date=date,
        qty=qty,
        value=value,
        movement_type=StockMovement.MovementType.OPENING,
        source_type=StockMovement.SourceType.OPENING,
        source_id='opening',
        user=user,
        notes=notes or f'Opening stock: {qty} @ {rate}',
    )


@transaction.atomic
def post_purchase_receipt(purchase_line, user, date=None) -> StockMovement:
    """Post purchase receipt movement."""
    from apps.purchasing.models import PurchaseLine
    if not isinstance(purchase_line, PurchaseLine):
        raise ValueError("Expected PurchaseLine")
    
    if date is None:
        date = purchase_line.purchase.date
    
    # Convert to stock UOM
    from apps.core.units import convert_qty
    qty_stock_uom = convert_qty(purchase_line.qty, purchase_line.uom, purchase_line.item.stock_uom)
    
    value = multiply_qty_rate(qty_stock_uom, purchase_line.rate)
    
    return post_movement(
        item=purchase_line.item,
        date=date,
        qty=qty_stock_uom,
        value=value,
        movement_type=StockMovement.MovementType.PURCHASE,
        source_type=StockMovement.SourceType.PURCHASE,
        source_id=purchase_line.purchase.id,
        user=user,
        notes=f'Purchase {purchase_line.purchase.bill_no}',
    )


@transaction.atomic
def post_production_issue(production_run_line, user, date=None) -> StockMovement:
    """Post production material issue (negative qty)."""
    from apps.production.models import ProductionRunLine
    if not isinstance(production_run_line, ProductionRunLine):
        raise ValueError("Expected ProductionRunLine")
    
    if date is None:
        date = production_run_line.run.date
    
    item = production_run_line.item
    actual_qty = q3(production_run_line.actual_qty)
    
    # Value at current WAC
    wac = get_item_wac(item, as_of_date=date)
    value = multiply_qty_rate(actual_qty, wac)
    
    movement = post_movement(
        item=item,
        date=date,
        qty=-actual_qty,  # Negative for issue
        value=-value,     # Negative value
        movement_type=StockMovement.MovementType.PRODUCTION_ISSUE,
        source_type=StockMovement.SourceType.PRODUCTION_RUN,
        source_id=production_run_line.run.id,
        user=user,
        notes=f'Production issue for run {production_run_line.run.code}',
    )
    
    # Update posted_qty on the line
    production_run_line.posted_qty = actual_qty
    production_run_line.save(update_fields=['posted_qty'])
    
    return movement


def get_or_create_run_batch(run):
    """
    FG batch for a production run (batch-tracked items only).
    Batch number = run code; mfg date = run date; expiry = run date +
    product shelf life.
    """
    import datetime
    fg_item = run.product.item
    if not fg_item.track_batch:
        return None
    batch, _ = Batch.objects.get_or_create(
        item=fg_item,
        batch_no=run.code,
        defaults={
            'mfg_date': run.date,
            'expiry_date': run.date + datetime.timedelta(days=run.product.shelf_life_days),
        },
    )
    return batch


@transaction.atomic
def post_production_output(run, user, date=None) -> StockMovement:
    """Post production output (finished good receipt), tagged with the run's batch."""
    from apps.production.models import ProductionRun
    if not isinstance(run, ProductionRun):
        raise ValueError("Expected ProductionRun")
    
    if date is None:
        date = run.date
    
    fg_item = run.product.item
    good_output = q3(run.good_output)
    
    # Post the ledger material cost itself as the FG value (exact — no
    # per-packet rounding that would drift paise).
    material_cost = run.get_material_cost()
    
    return post_movement(
        item=fg_item,
        date=date,
        qty=good_output,
        value=material_cost,
        movement_type=StockMovement.MovementType.PRODUCTION_OUTPUT,
        source_type=StockMovement.SourceType.PRODUCTION_RUN,
        source_id=run.id,
        user=user,
        batch=get_or_create_run_batch(run),
        notes=f'Production output for run {run.code}: {good_output} packets',
    )


def allocate_fefo(item: Item, qty: Decimal, date) -> list:
    """
    Split an issue of ``qty`` across batches, first-expiry-first-out.

    Returns [(batch_or_None, qty), ...]. Expired batches (expiry before
    ``date``) are never picked; raises InsufficientStockError when the
    sellable stock does not cover ``qty``.
    """
    from apps.inventory.selectors import get_batch_balances
    remaining = q3(qty)
    allocations = []
    for bucket in get_batch_balances(item, as_of_date=date):
        if remaining <= 0:
            break
        if bucket['expired']:
            continue
        take = min(bucket['qty'], remaining)
        allocations.append((bucket['batch'], q3(take)))
        remaining = q3(remaining - take)
    if remaining > 0:
        sellable = q3(qty - remaining)
        raise InsufficientStockError(
            f"Insufficient sellable (unexpired) stock for {item.code}: "
            f"{sellable} available, {q3(qty)} needed"
        )
    return allocations


def split_value(total: Decimal, parts: list) -> list:
    """
    Split a money total across quantities pro rata so that the parts add
    up to the total exactly (the last part takes the rounding remainder).
    """
    total = q2(total)
    qty_total = sum(parts, Decimal('0'))
    if qty_total == 0:
        return [Decimal('0.00') for _ in parts]
    values, running = [], Decimal('0')
    for i, part in enumerate(parts):
        if i == len(parts) - 1:
            values.append(q2(total - running))
        else:
            v = q2(total * part / qty_total)
            values.append(v)
            running += v
    return values


@transaction.atomic
def post_cost_adjustment(item: Item, value: Decimal, source_type: str, source_id: str, 
                         user, date=None, notes: str = '') -> StockMovement:
    """Post value-only cost adjustment (qty=0, value!=0)."""
    if date is None:
        date = timezone.now().date()
    value = q2(value)
    return post_movement(
        item=item,
        date=date,
        qty=Decimal('0'),
        value=value,
        movement_type=StockMovement.MovementType.COST_ADJUSTMENT,
        source_type=source_type,
        source_id=str(source_id),
        user=user,
        notes=notes,
    )


@transaction.atomic
def post_sale_dispatch(dispatch_line, user, date=None) -> list:
    """
    Post sale dispatch: negative FG qty valued at WAC.

    Batch-tracked items are picked first-expiry-first-out (FEFO): one ledger
    row per batch drawn, values split so they add up exactly to qty x WAC.
    Returns the list of movements posted.
    """
    from apps.sales.models import DispatchLine
    if not isinstance(dispatch_line, DispatchLine):
        raise ValueError("Expected DispatchLine")
    
    if date is None:
        date = dispatch_line.dispatch.date
    
    item = dispatch_line.product.item
    qty = q3(dispatch_line.qty)
    
    # Value at current WAC (batches carry quantity; valuation stays WAC)
    wac = get_item_wac(item, as_of_date=date)
    value = multiply_qty_rate(qty, wac)
    
    if item.track_batch:
        allocations = allocate_fefo(item, qty, date)
    else:
        allocations = [(None, qty)]
    values = split_value(value, [a[1] for a in allocations])
    
    movements = []
    for (batch, part_qty), part_value in zip(allocations, values):
        movements.append(post_movement(
            item=item,
            date=date,
            qty=-part_qty,
            value=-part_value,
            movement_type=StockMovement.MovementType.SALE_DISPATCH,
            source_type=StockMovement.SourceType.DISPATCH,
            source_id=dispatch_line.dispatch.id,
            user=user,
            batch=batch,
            notes=f'Dispatch {dispatch_line.dispatch.invoice.number}'
                  + (f' (batch {batch.batch_no})' if batch else ''),
        ))
    return movements


@transaction.atomic
def post_sales_return(credit_note, user, date=None) -> list:
    """
    Post sales returns for a credit note: one SALES_RETURN per invoice line
    for that line's own FG item, valued at its current WAC. Only if the
    invoice was actually dispatched (nothing left the factory otherwise).
    """
    from apps.sales.models import CreditNote, DispatchLine
    if not isinstance(credit_note, CreditNote):
        raise ValueError("Expected CreditNote")
    
    if date is None:
        date = credit_note.date
    
    invoice = credit_note.invoice
    if not invoice.dispatches.exists():
        return []  # nothing left the factory
    
    dispatch_ids = [str(d.id) for d in invoice.dispatches.all()]
    movements = []
    for line in invoice.lines.all():
        item = line.product.item
        qty = q3(line.qty)
        wac = get_item_wac(item, as_of_date=date)
        value = multiply_qty_rate(qty, wac)
        # Goods come back into the batches they left from.
        by_batch = {}
        for mv in StockMovement.objects.filter(
            item=item, source_type=StockMovement.SourceType.DISPATCH,
            source_id__in=dispatch_ids,
        ).select_related('batch'):
            by_batch[mv.batch] = by_batch.get(mv.batch, Decimal('0')) - mv.qty
        parts = [(b, q) for b, q in by_batch.items() if q > 0]
        if not parts or sum((q for _, q in parts), Decimal('0')) != qty:
            parts = [(None, qty)]
        values = split_value(value, [q for _, q in parts])
        for (batch, part_qty), part_value in zip(parts, values):
            movements.append(post_movement(
                item=item,
                date=date,
                qty=q3(part_qty),
                value=part_value,
                movement_type=StockMovement.MovementType.SALES_RETURN,
                source_type=StockMovement.SourceType.CREDIT_NOTE,
                source_id=credit_note.id,
                user=user,
                batch=batch,
                notes=f'Credit note {credit_note.number} return',
            ))
    
    return movements


@transaction.atomic
def post_adjustment(item: Item, qty: Decimal, user, date=None, reason: str = '', 
                    batch: Batch = None, value: Decimal = None) -> StockMovement:
    """Post stock adjustment with mandatory reason."""
    if not reason:
        raise ValueError("Adjustment requires a reason")
    
    if date is None:
        date = timezone.now().date()
    
    qty = q3(qty)
    
    if value is None:
        # Value at current WAC
        wac = get_item_wac(item, as_of_date=date)
        value = multiply_qty_rate(abs(qty), wac)
        if qty < 0:
            value = -value
    else:
        value = q2(value)
    
    return post_movement(
        item=item,
        date=date,
        qty=qty,
        value=value,
        movement_type=StockMovement.MovementType.ADJUSTMENT,
        source_type=StockMovement.SourceType.ADJUSTMENT,
        source_id=f'adj-{timezone.now().timestamp()}',
        user=user,
        batch=batch,
        notes=reason,
    )


@transaction.atomic
def reverse_movement(original: StockMovement, user, reason: str = '') -> StockMovement:
    """Create a reversal movement for an existing movement."""
    reversal = post_movement(
        item=original.item,
        date=timezone.now().date(),
        qty=-original.qty,
        value=-original.value,
        movement_type=StockMovement.MovementType.REVERSAL,
        source_type=original.source_type,
        source_id=original.source_id,
        user=user,
        batch=original.batch,
        reversal_of=original,
        notes=f'Reversal of #{original.id}: {reason}',
    )
    
    log_audit(user, 'StockMovement', original.id, 'REVERSE', before={
        'qty': str(original.qty),
        'value': str(original.value),
    }, after={
        'reversal_id': reversal.id,
        'reason': reason,
    })
    
    return reversal


@transaction.atomic
def true_up_fg_value(run, user) -> Decimal:
    """
    Idempotent: make the run's FG ledger value equal to
    material cost + direct overhead. The monthly pool share is allocated
    in the costing report only and is NOT posted to the ledger.
    Returns the posted delta (0 when already correct).
    """
    fg = run.product.item
    target = q2(run.get_material_cost() + run.get_direct_overhead_cost())
    posted = StockMovement.objects.filter(
        item=fg,
        source_type='production_run',
        source_id=str(run.id),
    ).aggregate(v=Sum('value'))['v'] or Decimal('0')
    delta = q2(target - posted)
    if delta != 0:
        post_cost_adjustment(
            fg, delta, 'production_run', run.id, user,
            run.date, notes='FG value true-up',
        )
    return delta


def get_item_wac(item: Item, as_of_date=None) -> Decimal:
    """Get weighted average cost for an item."""
    from apps.inventory.selectors import get_item_wac as selector_wac
    return selector_wac(item, as_of_date)