"""
Inventory views: stock summary, ledger, adjustments.
"""

from decimal import Decimal

from django.contrib import messages
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_POST
from django.contrib.auth.decorators import login_required

from apps.core.permissions import Role, role_required
from apps.masters.models import Item
from apps.inventory.selectors import get_stock_summary, get_stock_ledger, get_movements_for_source
from apps.inventory.models import StockMovement


@role_required(Role.PRODUCTION, Role.ADMIN, Role.OWNER, Role.ACCOUNTANT)
def stock_summary(request):
    summary = get_stock_summary()
    total_value = sum((s['value'] for s in summary), Decimal('0'))
    return render(request, 'inventory/stock_summary.html', {
        'summary': summary,
        'total_value': total_value,
    })


@role_required(Role.PRODUCTION, Role.ADMIN, Role.OWNER, Role.ACCOUNTANT)
def stock_ledger(request, item_id=None):
    items = Item.objects.filter(is_active=True)
    selected = None
    ledger = []
    if item_id:
        selected = get_object_or_404(Item, pk=item_id)
        ledger = get_stock_ledger(selected)
    return render(request, 'inventory/stock_ledger.html', {
        'items': items,
        'selected': selected,
        'ledger': ledger,
    })


@role_required(Role.ADMIN, Role.OWNER)
@require_POST
def adjust_stock(request):
    from apps.inventory import services as inv_services
    item_id = request.POST.get('item_id')
    qty = request.POST.get('qty')
    reason = request.POST.get('reason', '')
    
    try:
        item = Item.objects.get(id=item_id)
        inv_services.post_adjustment(item, Decimal(qty), 
                                      request.user, reason=reason)
        messages.success(request, f'Adjustment posted for {item.code}.')
    except (Item.DoesNotExist, ValueError) as e:
        messages.error(request, str(e))
    except (ArithmeticError, TypeError):
        messages.error(request, 'Enter a quantity, e.g. -2.5 or 10.')
    
    return redirect('inventory:stock_summary')