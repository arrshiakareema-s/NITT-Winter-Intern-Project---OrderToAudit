"""
Production services: create run, issue materials, complete run, edit posted run.
"""

from decimal import Decimal
from django.db import transaction
from django.utils import timezone
from apps.production.models import ProductionRun, ProductionRunLine, RunOverhead
from apps.inventory import services as inv_services
from apps.core.models import log_audit
from apps.core.money import q2, q3


@transaction.atomic
def create_run(product, bom, user, date=None, batches: Decimal = Decimal('1'), notes: str = '') -> ProductionRun:
    """Create a production run with planned lines from BOM."""
    from apps.core.units import convert_qty
    
    if date is None:
        date = timezone.now().date()
    
    run = ProductionRun.objects.create(
        product=product,
        bom=bom,
        batches=q3(batches),
        status=ProductionRun.Status.PLANNED,
        date=date,
        expected_output=q3(bom.expected_yield * batches),
        supervisor=user,
        notes=notes,
    )
    
    # Create planned lines
    for bom_line in bom.lines.all():
        planned = q3(bom_line.get_planned_qty(batches))
        ProductionRunLine.objects.create(
            run=run,
            item=bom_line.item,
            planned_qty=planned,
        )
    
    log_audit(user, 'ProductionRun', run.id, 'CREATE', after={
        'code': run.code,
        'product': product.item.code,
        'batches': str(batches),
        'expected_output': str(run.expected_output),
    })
    
    return run


@transaction.atomic
def start_run(run: ProductionRun, user) -> ProductionRun:
    """Mark run as in progress."""
    if run.status != ProductionRun.Status.PLANNED:
        raise ValueError(f"Run {run.code} is not in PLANNED status")
    run.status = ProductionRun.Status.IN_PROGRESS
    run.started_at = timezone.now()
    run.save(update_fields=['status', 'started_at'])
    log_audit(user, 'ProductionRun', run.id, 'UPDATE', before={'status': 'PLANNED'}, after={'status': 'IN_PROGRESS'})
    return run


@transaction.atomic
def issue_materials(run: ProductionRun, user, actual_qty_by_item: dict) -> list:
    """
    Issue materials for a run. Posts PRODUCTION_ISSUE movements for the delta
    between desired consumption and already posted quantity.
    
    actual_qty_by_item: {item_id: actual_qty}
    """
    posted_movements = []
    
    for line in run.lines.all():
        if line.item_id in actual_qty_by_item:
            desired = q3(actual_qty_by_item[line.item_id])
            delta = q3(desired - line.posted_qty)
            
            if delta == 0:
                continue
            
            if delta > 0:
                # Post additional issue
                line.actual_qty = desired
                line.posted_qty += delta
                line.save(update_fields=['actual_qty', 'posted_qty'])
                
                movement = inv_services.post_movement(
                    item=line.item,
                    date=run.date,
                    qty=-delta,
                    value=-inv_services.get_item_wac(line.item, as_of_date=run.date) * delta,
                    movement_type='PRODUCTION_ISSUE',
                    source_type='production_run',
                    source_id=run.id,
                    user=user,
                    notes=f'Production issue for run {run.code}',
                )
                posted_movements.append(movement)
            else:
                # Reduce previously posted - use reversal
                line.actual_qty = desired
                line.posted_qty += delta
                line.save(update_fields=['actual_qty', 'posted_qty'])
                
                movement = inv_services.post_movement(
                    item=line.item,
                    date=run.date,
                    qty=-delta,  # delta is negative, so -delta is positive
                    value=inv_services.get_item_wac(line.item, as_of_date=run.date) * (-delta),
                    movement_type='REVERSAL',
                    source_type='production_run',
                    source_id=run.id,
                    user=user,
                    notes=f'Reversal of over-issue for run {run.code}',
                )
                posted_movements.append(movement)
            
            line.compute_variance()
    
    run.status = ProductionRun.Status.IN_PROGRESS
    run.save(update_fields=['status'])
    
    log_audit(user, 'ProductionRun', run.id, 'UPDATE', after={
        'action': 'issue_materials',
        'items': str(actual_qty_by_item),
    })
    
    return posted_movements


@transaction.atomic
def record_actual_output(run: ProductionRun, user, actual_qty_by_item: dict) -> ProductionRun:
    """Record actual output (packaging and remaining lines), then post FG output."""
    # First post any remaining material issues
    issue_materials(run, user, actual_qty_by_item)
    
    # Post FG output
    inv_services.post_production_output(run, user, run.date)
    
    run.status = ProductionRun.Status.COMPLETED
    run.completed_at = timezone.now()
    run.save(update_fields=['status', 'completed_at'])
    
    log_audit(user, 'ProductionRun', run.id, 'POST', after={
        'status': 'COMPLETED',
        'good_output': str(run.good_output),
        'rejected_output': str(run.rejected_output),
    })
    
    return run


@transaction.atomic
def complete_run(run: ProductionRun, user, good_output: Decimal, rejected_output: Decimal, 
                 actual_qty_by_item: dict, overheads: list = None, wastage_by_item: dict = None) -> ProductionRun:
    """
    Complete a production run: record output, overheads, wastage.
    overheads: list of {kind, amount}
    wastage_by_item: {item_id: wastage_qty}
    """
    if run.status == ProductionRun.Status.COMPLETED:
        raise ValueError(f"Run {run.code} is already completed")
    
    # Update outputs
    run.good_output = q3(good_output)
    run.rejected_output = q3(rejected_output)
    
    # Record wastage
    if wastage_by_item:
        for line in run.lines.all():
            if line.item_id in wastage_by_item:
                line.wastage_qty = q3(wastage_by_item[line.item_id])
                line.save(update_fields=['wastage_qty'])
    
    # Add overheads
    if overheads:
        for overhead in overheads:
            RunOverhead.objects.create(
                run=run,
                kind=overhead['kind'],
                amount=q2(overhead['amount']),
            )
    
    # Issue materials
    issue_materials(run, user, actual_qty_by_item)
    
    # Post FG output
    inv_services.post_production_output(run, user, run.date)
    
    # Post cost adjustment for overheads (value-only)
    total_overhead = run.get_overhead_cost()
    if total_overhead > 0:
        inv_services.post_cost_adjustment(
            item=run.product.item,
            value=total_overhead,
            source_type='production_run',
            source_id=run.id,
            user=user,
            date=run.date,
            notes=f'Overhead allocation for run {run.code}',
        )
    
    run.status = ProductionRun.Status.COMPLETED
    run.completed_at = timezone.now()
    run.save(update_fields=['status', 'completed_at', 'good_output', 'rejected_output'])
    
    log_audit(user, 'ProductionRun', run.id, 'POST', after={
        'status': 'COMPLETED',
        'good_output': str(good_output),
        'rejected_output': str(rejected_output),
        'total_cost': str(run.get_total_cost()),
        'cost_per_packet': str(run.get_cost_per_packet()),
    })
    
    return run


@transaction.atomic
def edit_posted_run(run: ProductionRun, user, new_actual_qty_by_item: dict) -> ProductionRun:
    """
    Edit a posted run: compare desired consumption with posted_qty and post delta.
    """
    if run.status != ProductionRun.Status.COMPLETED:
        raise ValueError(f"Run {run.code} is not completed")
    
    log_audit(user, 'ProductionRun', run.id, 'UPDATE', before={
        'lines': {str(line.item_id): str(line.actual_qty) for line in run.lines.all()},
    }, after={
        'lines': {str(k): str(v) for k, v in new_actual_qty_by_item.items()},
    })
    
    return issue_materials(run, user, new_actual_qty_by_item)