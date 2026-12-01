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


def _must_change_password(request, account):
    return (
        account.must_change_password
        and getattr(request.resolver_match, 'url_name', None)
        not in {'password_change', 'college_logout'}
    )


def college_login_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.session.get(COLLEGE_SESSION_KEY):
            return redirect('college_001:college_login')
        if not _session_matches_tenant(request):
            request.session.flush()
            return redirect('college_001:college_login')
        account = get_object_or_404(
            CollegeAccount.objects.select_related('college', 'department'),
            id=request.session[COLLEGE_SESSION_KEY],
            college__college_id=get_current_college_id(),
            college__is_active=True,
            is_active=True,
        )
        if request.session.get(COLLEGE_ROLE_KEY) != account.role:
            request.session.flush()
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
            if not request.session.get(COLLEGE_SESSION_KEY):
                return redirect('college_001:college_login')
            if not _session_matches_tenant(request):
                request.session.flush()
                return redirect('college_001:college_login')
            account = get_object_or_404(
                CollegeAccount.objects.select_related('college', 'department'),
                id=request.session[COLLEGE_SESSION_KEY],
                college__college_id=get_current_college_id(),
                college__is_active=True,
                is_active=True,
            )
            if request.session.get(COLLEGE_ROLE_KEY) != account.role:
                request.session.flush()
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
