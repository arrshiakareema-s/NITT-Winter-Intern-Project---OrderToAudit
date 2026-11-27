"""
Costing: cost per run, per product, overhead allocation.
Computed from ledger and production data - no separate models needed.
"""

from decimal import Decimal
from django.db.models import Sum
from apps.core.money import q2, q4, divide_money_qty
from apps.production.models import ProductionRun, RunOverhead, MonthlyOverhead


def get_run_cost_breakdown(run: ProductionRun) -> dict:
    """Full cost breakdown for a run."""
    materials = run.get_material_cost()
    direct_overheads = run.get_direct_overhead_cost()
    pool_share = run.get_pool_overhead_share()
    total = q2(materials + direct_overheads + pool_share)
    
    cost_per_packet = divide_money_qty(total, run.good_output) if run.good_output > 0 else Decimal('0')
    
    # Standard cost per packet from BOM at current WAC
    from apps.inventory.selectors import get_item_wac
    bom_cost = Decimal('0')
    for line in run.bom.lines.all():
        wac = get_item_wac(line.item)
        bom_cost += q2(line.get_planned_qty(Decimal('1')) * wac)
    standard_cost_per_packet = divide_money_qty(bom_cost, run.bom.expected_yield) if run.bom.expected_yield > 0 else Decimal('0')
    
    margin = q2(run.product.default_price - cost_per_packet)
    
    return {
        'run': run,
        'materials': materials,
        'direct_overheads': direct_overheads,
        'pool_share': pool_share,
        'total': total,
        'cost_per_packet': cost_per_packet,
        'standard_cost_per_packet': standard_cost_per_packet,
        'selling_price': run.product.default_price,
        'margin': margin,
        'margin_pct': q2(margin / run.product.default_price * Decimal('100')) if run.product.default_price > 0 else Decimal('0'),
    }


def get_product_costs(product, from_date=None, to_date=None) -> list:
    """Cost per packet by product for a date range."""
    runs = ProductionRun.objects.filter(product=product, status=ProductionRun.Status.COMPLETED)
    if from_date:
        runs = runs.filter(date__gte=from_date)
    if to_date:
        runs = runs.filter(date__lte=to_date)
    
    return [get_run_cost_breakdown(run) for run in runs]


def get_all_product_costs(from_date=None, to_date=None) -> list:
    """Cost summary for all products."""
    from apps.masters.models import Product
    products = Product.objects.filter(is_active=True)
    return [{
        'product': product,
        'costs': get_product_costs(product, from_date, to_date),
    } for product in products]


def add_run_overhead(run: ProductionRun, kind: str, amount: Decimal, user) -> RunOverhead:
    """Add a direct overhead to a run (posts COST_ADJUSTMENT)."""
    from apps.inventory import services as inv_services
    from django.db import transaction
    from apps.core.models import log_audit
    
    with transaction.atomic():
        overhead = RunOverhead.objects.create(
            run=run,
            kind=kind,
            amount=q2(amount),
        )
        
        # Post value-only cost adjustment on FG
        inv_services.post_cost_adjustment(
            item=run.product.item,
            value=q2(amount),
            source_type='production_run',
            source_id=run.id,
            user=user,
            date=run.date,
            notes=f'Overhead {kind} for run {run.code}',
        )
        
        log_audit(user, 'RunOverhead', overhead.id, 'CREATE', after={
            'run': run.code,
            'kind': kind,
            'amount': str(amount),
        })
        
        return overhead


def add_monthly_overhead(month, kind: str, amount: Decimal, user) -> MonthlyOverhead:
    """Add a monthly overhead pool entry."""
    from apps.core.models import log_audit
    
    overhead = MonthlyOverhead.objects.create(
        month=month,
        kind=kind,
        amount=q2(amount),
    )
    
    log_audit(user, 'MonthlyOverhead', overhead.id, 'CREATE', after={
        'month': str(month),
        'kind': kind,
        'amount': str(amount),
    })
    
    return overhead