from functools import wraps
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect

from config.tenant_context import get_current_college_id
from ..models import College, CollegeAccount

COLLEGE_SESSION_KEY = 'college_001_account_id'
COLLEGE_ROLE_KEY = 'college_001_role'


def _session_matches_tenant(request):
    tenant_id = get_current_college_id()
    session_tenant_id = request.session.get('college_tenant_id')
    if session_tenant_id == tenant_id:
        return True
    return tenant_id == '001' and session_tenant_id is None


def _clear_tenant_session(request):
    for key in (COLLEGE_SESSION_KEY, COLLEGE_ROLE_KEY, 'college_tenant_id', 'super_admin_portal_mode'):
        request.session.pop(key, None)


def _must_change_password(request, account):
    if request.session.get('super_admin_portal_mode') and getattr(request.user, 'is_superuser', False):
        return False
    return (
        account.must_change_password
        and getattr(request.resolver_match, 'url_name', None)
        not in {'password_change', 'college_logout'}
    )


def _resolve_tenant_account(request):
    if not request.session.get(COLLEGE_SESSION_KEY):
        return None
    if not _session_matches_tenant(request):
        _clear_tenant_session(request)
        return None
    account = (
        CollegeAccount.objects.select_related('college', 'department')
        .filter(
            id=request.session[COLLEGE_SESSION_KEY],
            college__college_id=get_current_college_id(),
            college__is_active=True,
            is_active=True,
        )
        .first()
    )
    if account is None or request.session.get(COLLEGE_ROLE_KEY) != account.role:
        _clear_tenant_session(request)
        return None
    return account


def college_login_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        account = _resolve_tenant_account(request)
        if account is None:
            return redirect('college_001:college_login')
        if _must_change_password(request, account):
            return redirect('college_001:password_change')
        request.college_account = account
        request.college = account.college
        return view(request, *args, **kwargs)
    return wrapped


def role_required(*allowed_roles):
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            account = _resolve_tenant_account(request)
            if account is None:
                return redirect('college_001:college_login')
            if _must_change_password(request, account):
                return redirect('college_001:password_change')
            request.college_account = account
            request.college = account.college
            if account.role not in allowed_roles:
                raise PermissionDenied
            return view(request, *args, **kwargs)
        return wrapped
    return decorator
