"""
Core context processors: provide user_role to templates.
"""

from apps.core.permissions import get_user_role, Role


def role_context(request):
    """Expose the current user's role for template navigation."""
    role = get_user_role(request.user) if request.user.is_authenticated else ''
    return {
        'user_role': role,
        'is_salesman': role in (Role.SALESMAN, Role.ADMIN, Role.OWNER),
        'is_admin': role in (Role.ADMIN, Role.OWNER),
        'is_production': role in (Role.PRODUCTION, Role.OWNER),
        'is_reports': role in (Role.ACCOUNTANT, Role.OWNER, Role.ADMIN),
        'is_owner': role in (Role.OWNER,),
    }