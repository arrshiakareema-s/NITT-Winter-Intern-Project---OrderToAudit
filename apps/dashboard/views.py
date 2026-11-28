"""
Dashboard views: role-based landing and owner summary.
"""

from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect
from django.utils import timezone

from apps.core.permissions import Role, user_has_role, role_required
from apps.inventory.selectors import get_stock_summary, get_batch_stock_report
from apps.production.planning import get_production_plan
from apps.masters.models import Item, Product
from apps.sales.models import Order, Invoice, Payment
from apps.production.models import ProductionRun
from apps.sales import services as sales_services


@login_required
def home(request):
    """Redirect to role-appropriate home."""
    if user_has_role(request.user, Role.SALESMAN) and not user_has_role(request.user, Role.OWNER):
        return redirect('sales:my_orders')
    if user_has_role(request.user, Role.PRODUCTION) and not user_has_role(request.user, Role.OWNER):
        return redirect('production:run_list')
    return owner_dashboard(request)


def get_pending_dispatch_count() -> int:
    """Posted invoices with no dispatch yet."""
    return Invoice.objects.filter(
        status=Invoice.Status.POSTED,
        dispatches__isnull=True,
    ).count()


@role_required(Role.OWNER, Role.ADMIN, Role.ACCOUNTANT)
def owner_dashboard(request):
    """Owner/admin/accountant dashboard."""
    today = timezone.now().date()
    month_start = today.replace(day=1)
    
    stock = get_stock_summary()
    context = {
        'today_orders': Order.objects.filter(date=today).count(),
        'submitted_orders': Order.objects.filter(status=Order.Status.SUBMITTED).count(),
        'pending_dispatch': get_pending_dispatch_count(),
        'fg_products': Product.objects.filter(is_active=True),
        'product_costs': get_product_costs(),
        'stock': stock,
        'low_stock_items': [s for s in stock if s['is_low']],
        'expiry_alerts': [r for r in get_batch_stock_report()
                          if r['status'] in ('NEAR EXPIRY', 'EXPIRED')],
        'plan_alerts': [r for r in get_production_plan() if r['batches'] > 0],
        'flagged_runs': ProductionRun.objects.filter(
            status=ProductionRun.Status.COMPLETED,
            lines__flagged=True,
        ).distinct().order_by('-date')[:5],
        'top_debtors': get_top_debtors(5),
        'total_outstanding': get_total_outstanding(),
        'month_sales': get_month_sales(month_start),
        'recent_orders': Order.objects.order_by('-created_at')[:10],
    }
    return render(request, 'dashboard/owner.html', context)


def get_top_debtors(limit: int):
    """Top debtors by outstanding."""
    from apps.masters.models import Customer
    debtors = []
    for customer in Customer.objects.filter(is_active=True):
        outstanding = sales_services.get_customer_outstanding(customer)
        if outstanding > 0:
            debtors.append({'customer': customer, 'outstanding': outstanding})
    debtors.sort(key=lambda d: -d['outstanding'])
    return debtors[:limit]


def get_total_outstanding() -> Decimal:
    from apps.masters.models import Customer
    total = Decimal('0')
    for customer in Customer.objects.filter(is_active=True):
        total += sales_services.get_customer_outstanding(customer)
    return total


def get_month_sales(month_start):
    from django.db.models import Sum
    result = Invoice.objects.filter(
        date__gte=month_start,
        status=Invoice.Status.POSTED,
    ).aggregate(total=Sum('total'))
    return result['total'] or Decimal('0')

def get_product_costs():
    """Latest completed run per product: actual cost per packet and margin."""
    from apps.costing.services import get_run_cost_breakdown
    rows = []
    for product in Product.objects.filter(is_active=True).select_related('item'):
        run = ProductionRun.objects.filter(
            product=product, status=ProductionRun.Status.COMPLETED,
        ).order_by('-date', '-id').first()
        breakdown = get_run_cost_breakdown(run) if run else None
        rows.append({'product': product, 'run': run, 'cost': breakdown})
    return rows
