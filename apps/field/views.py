"""
Visit log views: salesman check-in (mobile) and the day's route; admin/owner
see every salesman's visits.
"""

import datetime

from django.contrib import messages
from django.contrib.auth.models import User
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.permissions import Role, get_accessible_customers, role_required, user_has_any_role
from apps.field import services
from apps.field.models import Visit


@role_required(Role.SALESMAN, Role.ADMIN, Role.OWNER)
def visit_log(request):
    try:
        day = datetime.date.fromisoformat(request.GET.get('date', ''))
    except ValueError:
        day = timezone.localdate()
    visits = Visit.objects.filter(checked_in_at__date=day).select_related('customer', 'salesman')
    see_all = user_has_any_role(request.user, [Role.ADMIN, Role.OWNER])
    salesman_id = request.GET.get('salesman', '')
    if not see_all:
        visits = visits.filter(salesman=request.user)
    elif salesman_id.isdigit():
        visits = visits.filter(salesman_id=int(salesman_id))
    ordered = list(visits.order_by('checked_in_at'))
    return render(request, 'field/visit_log.html', {
        'visits': ordered,
        'day': day,
        'route_url': services.route_url(ordered),
        'customers': get_accessible_customers(request.user).filter(is_active=True),
        'purposes': Visit.Purpose.choices,
        'see_all': see_all,
        'salesmen': User.objects.filter(groups__name=Role.SALESMAN).order_by('username'),
        'salesman_id': salesman_id,
        'off_site_m': services.OFF_SITE_METRES,
    })


@role_required(Role.SALESMAN)
@require_POST
def check_in_view(request):
    customer_id = request.POST.get('customer_id', '')
    if not customer_id.isdigit():
        messages.error(request, 'Pick a customer to check in at.')
        return redirect('field:visit_log')
    customer = get_object_or_404(get_accessible_customers(request.user), pk=int(customer_id))
    try:
        visit = services.check_in(
            request.user, customer,
            purpose=request.POST.get('purpose') or Visit.Purpose.ORDER,
            latitude=request.POST.get('latitude'), longitude=request.POST.get('longitude'),
            accuracy_m=request.POST.get('accuracy'), notes=request.POST.get('notes', ''),
        )
    except (ValueError, ArithmeticError) as e:
        messages.error(request, f'Check-in failed: {e}')
        return redirect('field:visit_log')
    if not visit.has_gps:
        messages.warning(request, f'Checked in at {customer.name} without GPS (location was not shared).')
    elif visit.off_site:
        messages.warning(request, f'Checked in at {customer.name}, but {visit.distance_m} m from the shop.')
    else:
        messages.success(request, f'Checked in at {customer.name}.')
    if request.POST.get('then') == 'order':
        return redirect(f"/sales/orders/new/?customer={customer.id}")
    return redirect('field:visit_log')
