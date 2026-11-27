"""
Permissions and role-based access control.
Uses Django groups; enforce in decorator and queryset scoping.
"""

from functools import wraps
from django.shortcuts import redirect
from django.contrib import messages
from django.http import HttpResponseForbidden
from django.urls import reverse


# Role group names
class Role:
    SALESMAN = 'Salesman'
    ADMIN = 'Admin'
    PRODUCTION = 'Production'
    ACCOUNTANT = 'Accountant'
    OWNER = 'Owner'
    ALL = [SALESMAN, ADMIN, PRODUCTION, ACCOUNTANT, OWNER]


def user_has_role(user, role: str) -> bool:
    """Check if user belongs to a role group."""
    if user.is_superuser:
        return True
    return user.groups.filter(name=role).exists()


def user_has_any_role(user, roles: list) -> bool:
    """Check if user belongs to any of the given roles."""
    if user.is_superuser:
        return True
    return user.groups.filter(name__in=roles).exists()


def get_user_role(user) -> str:
    """Get the primary role of a user (first matching group)."""
    if user.is_superuser:
        return Role.OWNER
    group = user.groups.first()
    return group.name if group else ''


def role_required(*roles):
    """Decorator to restrict view to specific roles."""
    def decorator(view_func):
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect(f"{reverse('login')}?next={request.path}")
            if not user_has_any_role(request.user, roles):
                messages.error(request, 'You do not have permission to access this page.')
                return HttpResponseForbidden('Permission denied')
            return view_func(request, *args, **kwargs)
        return wrapper
    return decorator


class RoleRequiredMixin:
    """Class-based view mixin for role checking."""
    allowed_roles = []
    
    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect(f"{reverse('login')}?next={request.path}")
        if not user_has_any_role(request.user, self.allowed_roles):
            messages.error(request, 'You do not have permission to access this page.')
            return HttpResponseForbidden('Permission denied')
        return super().dispatch(request, *args, **kwargs)


# Queryset scoping helpers
def filter_queryset_by_role(queryset, user, model_name: str):
    """Apply role-based filtering to queryset."""
    role = get_user_role(user)
    
    if role in [Role.OWNER, Role.ACCOUNTANT, Role.ADMIN]:
        return queryset  # Full access
    
    if role == Role.SALESMAN:
        # Salesman sees only their own data
        if model_name in ['Order', 'Invoice', 'Payment', 'Customer']:
            return queryset.filter(salesman=user)
        if model_name == 'Dispatch':
            return queryset.filter(invoice__salesman=user)
    
    if role == Role.PRODUCTION:
        # Production sees production, inventory, purchasing
        if model_name in ['ProductionRun', 'Purchase', 'StockMovement', 'Batch', 'Item']:
            return queryset
        return queryset.none()  # No access to sales data
    
    return queryset.none()


def get_accessible_customers(user):
    """Get customers accessible to user based on role."""
    from apps.masters.models import Customer
    role = get_user_role(user)
    
    if role in [Role.OWNER, Role.ACCOUNTANT, Role.ADMIN]:
        return Customer.objects.all()
    if role == Role.SALESMAN:
        return Customer.objects.filter(assigned_salesman=user)
    if role == Role.PRODUCTION:
        return Customer.objects.none()
    return Customer.objects.none()


def get_accessible_items(user):
    """Get items accessible to user based on role."""
    from apps.masters.models import Item
    role = get_user_role(user)
    
    if role in [Role.OWNER, Role.ACCOUNTANT, Role.ADMIN, Role.PRODUCTION]:
        return Item.objects.all()
    if role == Role.SALESMAN:
        # Salesman sees finished goods only for ordering
        return Item.objects.filter(type=Item.Type.FG)
    return Item.objects.none()