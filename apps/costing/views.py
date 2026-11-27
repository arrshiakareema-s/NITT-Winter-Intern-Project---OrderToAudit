"""
Costing views: cost per run, per product, overhead entry.
"""

from django.contrib import messages
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_POST
from decimal import Decimal

from apps.core.permissions import Role, role_required
from apps.production.models import ProductionRun
from apps.costing import services as costing_services


@role_required(Role.OWNER, Role.ADMIN, Role.ACCOUNTANT, Role.PRODUCTION)
def run_costs(request):
    runs = ProductionRun.objects.filter(status=ProductionRun.Status.COMPLETED).select_related('product__item')
    breakdowns = [costing_services.get_run_cost_breakdown(run) for run in runs]
    return render(request, 'costing/run_costs.html', {'breakdowns': breakdowns})


@role_required(Role.OWNER, Role.ADMIN, Role.ACCOUNTANT, Role.PRODUCTION)
def product_costs(request):
    from apps.masters.models import Product
    from django.utils import timezone
    month_start = timezone.now().date().replace(day=1)
    products = Product.objects.filter(is_active=True).select_related('item')
    data = []
    for product in products:
        breakdowns = costing_services.get_product_costs(product, from_date=month_start)
        data.append({'product': product, 'breakdowns': breakdowns})
    return render(request, 'costing/product_costs.html', {'data': data})


@role_required(Role.PRODUCTION, Role.ADMIN, Role.OWNER)
@require_POST
def add_run_overhead(request, pk):
    run = get_object_or_404(ProductionRun, pk=pk)
    kind = request.POST.get('kind')
    amount = request.POST.get('amount')
    
    try:
        costing_services.add_run_overhead(run, kind, Decimal(amount), request.user)
        messages.success(request, f'Overhead added to run {run.code}.')
    except ValueError as e:
        messages.error(request, str(e))
    
    return redirect('production:run_detail', pk=pk)