"""
Production views: runs, issues, completion, overheads, purchases.
"""

import decimal
import json
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.permissions import Role, role_required
from apps.masters.models import Item, Product, Bom
from apps.production.models import ProductionRun, RunOverhead, MonthlyOverhead
from apps.production import services as production_services
from apps.purchasing import services as purchasing_services
from apps.purchasing.models import Purchase
from apps.inventory import services as inv_services
from apps.inventory.selectors import get_stock_summary
from apps.masters.models import Unit


@role_required(Role.PRODUCTION, Role.ADMIN, Role.OWNER)
def run_list(request):
    runs = ProductionRun.objects.select_related('product', 'bom').prefetch_related('lines')
    return render(request, 'production/run_list.html', {'runs': runs})


@role_required(Role.PRODUCTION, Role.ADMIN, Role.OWNER)
def run_detail(request, pk):
    run = get_object_or_404(ProductionRun, pk=pk)
    lines = run.lines.select_related('item').all()
    from apps.inventory.models import Batch
    fg_batch = Batch.objects.filter(item=run.product.item, batch_no=run.code).first()
    return render(request, 'production/run_detail.html',
                  {'run': run, 'lines': lines, 'fg_batch': fg_batch})


@role_required(Role.PRODUCTION, Role.OWNER)
def new_run(request):
    products = Product.objects.filter(is_active=True).select_related('item')
    return render(request, 'production/new_run.html', {'products': products})


@role_required(Role.PRODUCTION, Role.OWNER)
@require_POST
def create_run_view(request):
    product_id = request.POST.get('product_id')
    bom_id = request.POST.get('bom_id')
    batches = request.POST.get('batches', '1')
    
    try:
        product = Product.objects.get(id=product_id)
        if bom_id:
            bom = Bom.objects.get(id=bom_id)
        else:
            bom = product.boms.filter(is_active=True).order_by('-version').first()
        if not bom:
            messages.error(request, 'No active BOM for this product.')
            return redirect('production:new_run')
        
        run = production_services.create_run(
            product=product, bom=bom, user=request.user,
            batches=Decimal(batches),
        )
        messages.success(request, f'Run {run.code} created.')
        return redirect('production:run_detail', pk=run.id)
    except (Product.DoesNotExist, Bom.DoesNotExist, ValueError) as e:
        messages.error(request, str(e))
        return redirect('production:new_run')


@role_required(Role.PRODUCTION, Role.OWNER)
@require_POST
def start_run_view(request, pk):
    run = get_object_or_404(ProductionRun, pk=pk)
    try:
        production_services.start_run(run, request.user)
        messages.success(request, f'Run {run.code} started.')
    except ValueError as e:
        messages.error(request, str(e))
    return redirect('production:run_detail', pk=pk)


@role_required(Role.PRODUCTION, Role.OWNER)
def issue_form(request, pk):
    run = get_object_or_404(ProductionRun, pk=pk)
    lines = run.lines.select_related('item', 'item__stock_uom').all()
    return render(request, 'production/issue_form.html', {'run': run, 'lines': lines})


@role_required(Role.PRODUCTION, Role.OWNER)
@require_POST
def issue_materials_view(request, pk):
    run = get_object_or_404(ProductionRun, pk=pk)
    
    try:
        actual_qty_by_item = {}
        for key, value in request.POST.items():
            if key.startswith('actual_') and value.strip():  # blank = leave this line as is
                item_id = int(key.split('_')[1])
                actual_qty_by_item[item_id] = Decimal(value)
        production_services.issue_materials(run, request.user, actual_qty_by_item)
        messages.success(request, f'Materials issued for run {run.code}.')
    except ValueError as e:
        messages.error(request, str(e))
    except inv_services.InsufficientStockError as e:
        messages.error(request, str(e))
    except decimal.InvalidOperation:
        messages.error(request, 'Enter a number for every quantity.')
        return redirect('production:issue_form', pk=pk)
    
    return redirect('production:run_detail', pk=pk)


@role_required(Role.PRODUCTION, Role.OWNER)
def complete_form(request, pk):
    run = get_object_or_404(ProductionRun, pk=pk)
    lines = run.lines.select_related('item').all()
    return render(request, 'production/complete_form.html', {'run': run, 'lines': lines})


@role_required(Role.PRODUCTION, Role.OWNER)
@require_POST
def complete_run_view(request, pk):
    run = get_object_or_404(ProductionRun, pk=pk)
    
    try:
        good_output = Decimal(request.POST.get('good_output') or '0')
        rejected_output = Decimal(request.POST.get('rejected_output') or '0')
        actual_qty_by_item = {}
        wastage_by_item = {}
        for key, value in request.POST.items():
            if key.startswith('actual_') and value.strip():  # blank = keep what was issued
                actual_qty_by_item[int(key.split('_')[1])] = Decimal(value)
            elif key.startswith('wastage_'):
                wastage_by_item[int(key.split('_')[1])] = Decimal(value or '0')
        overheads = []
        for kind, _ in RunOverhead.Kind.choices:
            amount = request.POST.get(f'overhead_{kind}', '')
            if amount:
                overheads.append({'kind': kind, 'amount': Decimal(amount)})
    except (decimal.InvalidOperation, ValueError):
        messages.error(request, 'Enter a number for every quantity and amount.')
        return redirect('production:complete_form', pk=pk)
    
    try:
        production_services.complete_run(
            run, request.user,
            good_output=good_output,
            rejected_output=rejected_output,
            actual_qty_by_item=actual_qty_by_item,
            overheads=overheads,
            wastage_by_item=wastage_by_item,
        )
        messages.success(request, f'Run {run.code} completed. Cost per packet: ₹{run.get_cost_per_packet()}')
    except ValueError as e:
        messages.error(request, str(e))
    except inv_services.InsufficientStockError as e:
        messages.error(request, str(e))
    except decimal.InvalidOperation as e:
        messages.error(request, f'Invalid number: {e}')
    
    return redirect('production:run_detail', pk=pk)


@role_required(Role.PRODUCTION, Role.OWNER)
def edit_run_view(request, pk):
    """Edit a completed run (consumption + good output + mandatory reason)."""
    run = get_object_or_404(ProductionRun, pk=pk)
    lines = run.lines.select_related('item').all()
    return render(request, 'production/edit_run.html', {'run': run, 'lines': lines})


@role_required(Role.PRODUCTION, Role.OWNER)
@require_POST
def edit_run_post_view(request, pk):
    run = get_object_or_404(ProductionRun, pk=pk)
    actual = {}
    try:
        for key, value in request.POST.items():
            if key.startswith('actual_') and value.strip():
                actual[int(key.split('_')[1])] = Decimal(value)
    except (ValueError, decimal.InvalidOperation):
        messages.error(request, 'Enter a number for every quantity.')
        return redirect('production:edit_run', pk=pk)
    
    good_output_raw = request.POST.get('good_output', '').strip()
    reason = request.POST.get('reason', '')
    
    try:
        production_services.edit_posted_run(
            run, request.user, actual,
            good_output=Decimal(good_output_raw) if good_output_raw else None,
            reason=reason,
        )
        messages.success(request, f'Run {run.code} updated (still COMPLETED).')
    except (ValueError, decimal.InvalidOperation) as e:
        messages.error(request, f'Could not edit run: {e}')
    except inv_services.InsufficientStockError as e:
        messages.error(request, f'Could not edit run: {e}')
    
    return redirect('production:run_detail', pk=pk)


# ---------- Purchases ----------

@role_required(Role.PRODUCTION, Role.ADMIN, Role.OWNER)
def purchase_list(request):
    purchases = Purchase.objects.select_related('supplier').prefetch_related('lines__item')
    return render(request, 'production/purchase_list.html', {'purchases': purchases})


@role_required(Role.PRODUCTION, Role.OWNER)
def purchase_entry(request):
    from apps.masters.models import Supplier
    suppliers = Supplier.objects.filter(is_active=True)
    items = Item.objects.filter(type__in=[Item.Type.RAW, Item.Type.PACK], is_active=True).select_related('stock_uom')
    return render(request, 'production/purchase_entry.html', {
        'suppliers': suppliers,
        'items': items,
    })


@role_required(Role.PRODUCTION, Role.OWNER)
@require_POST
def create_purchase_view(request):
    import logging
    from apps.core.money import parse_decimal
    logger = logging.getLogger(__name__)
    from apps.masters.models import Supplier
    supplier_id = request.POST.get('supplier_id')
    bill_no = request.POST.get('bill_no', '')
    
    lines = []
    for key, value in request.POST.items():
        if key.startswith('qty_'):
            idx = key.split('_')[1]
            item_id = request.POST.get(f'item_{idx}')
            qty = request.POST.get(f'qty_{idx}')
            rate = request.POST.get(f'rate_{idx}')
            if item_id and qty and rate:
                try:
                    item = Item.objects.get(id=item_id)
                    lines.append({
                        'item': item,
                        'qty': parse_decimal(qty, 'quantity'),
                        'uom': item.stock_uom,
                        'rate': parse_decimal(rate, 'rate'),
                    })
                except (Item.DoesNotExist, ValueError) as e:
                    messages.error(request, str(e))
                    return redirect('production:purchase_entry')
    
    try:
        supplier = Supplier.objects.get(id=supplier_id)
        if not lines:
            messages.error(request, 'No purchase lines entered.')
            return redirect('production:purchase_entry')
        
        purchase = purchasing_services.create_purchase(
            supplier=supplier, date=timezone.now().date(),
            user=request.user, lines=lines, bill_no=bill_no,
        )
        messages.success(request, f'Purchase {purchase.number} posted to stock.')
    except Supplier.DoesNotExist as e:
        messages.error(request, str(e))
    except ValueError as e:
        messages.error(request, str(e))
    except Exception:
        logger.exception('Unexpected error creating purchase')
        messages.error(request, 'Something went wrong posting the purchase.')
    
    return redirect('production:purchase_list')


# ---------- Stock screens ----------

@role_required(Role.PRODUCTION, Role.ADMIN, Role.OWNER)
def stock_view(request):
    summary = get_stock_summary()
    return render(request, 'production/stock.html', {'summary': summary})


@role_required(Role.PRODUCTION, Role.OWNER)
@require_POST
def stock_adjustment_view(request):
    from apps.inventory import services as inv_services
    item_id = request.POST.get('item_id')
    qty = request.POST.get('qty')
    reason = request.POST.get('reason', '')
    
    try:
        item = Item.objects.get(id=item_id)
        inv_services.post_adjustment(item, Decimal(qty), request.user, reason=reason)
        messages.success(request, f'Adjustment posted for {item.code}.')
    except (Item.DoesNotExist, ValueError) as e:
        messages.error(request, str(e))
    except (decimal.InvalidOperation, TypeError):
        messages.error(request, 'Enter a quantity, e.g. -2.5 or 10.')
    
    return redirect('production:stock')


@role_required(Role.PRODUCTION, Role.ADMIN, Role.OWNER, Role.ACCOUNTANT)
def overhead_entry(request):
    month = timezone.now().date().replace(day=1)
    overheads = MonthlyOverhead.objects.all()[:20]
    return render(request, 'production/overhead_entry.html', {
        'month': month,
        'monthly_overheads': overheads,
        'kinds': RunOverhead.Kind.choices,
    })


@role_required(Role.PRODUCTION, Role.OWNER)
@require_POST
def create_monthly_overhead_view(request):
    from apps.costing import services as costing_services
    month_str = request.POST.get('month')
    kind = request.POST.get('kind')
    amount = request.POST.get('amount')
    
    try:
        month = timezone.datetime.strptime(month_str, '%Y-%m-%d').date()
        costing_services.add_monthly_overhead(month, kind, Decimal(amount), request.user)
        messages.success(request, 'Monthly overhead added.')
    except (ValueError, TypeError, decimal.InvalidOperation) as e:
        messages.error(request, str(e))
    
    return redirect('production:overhead_entry')

@role_required(Role.PRODUCTION, Role.ADMIN, Role.OWNER)
def production_plan(request):
    """What to make to fulfil open orders, and the material it needs."""
    from apps.production.planning import get_production_plan, get_material_requirements
    plan = get_production_plan()
    return render(request, 'production/plan.html', {
        'plan': plan,
        'materials': get_material_requirements(plan),
    })
