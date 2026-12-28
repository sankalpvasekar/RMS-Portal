import time
from django import forms
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.models import User
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from config.tenant_context import (
    CollegeTenant,
    college_database_ready,
    college_url_slug,
    register_college_database,
    reset_current_tenant,
    set_current_tenant,
)
from colleges.shivaji_polytechnic_college.models import College, CollegeAccount
from colleges.shivaji_polytechnic_college.permissions import COLLEGE_ROLE_KEY, COLLEGE_SESSION_KEY
from colleges.shivaji_polytechnic_college.services.auth_service import authenticate_college_account
from .models import (
    CollegeRegistry,
    CollegeProvisioningLog,
    PlatformAnnouncement,
    SupportTicket,
    TenantLoginIndex,
)
from .services.login_index import extract_identifier_keys
from .services.provisioning import (
    create_college_admin,
    list_college_admins,
    next_college_id,
    provision_college,
    update_college,
    update_college_admin,
)


class PublicFeedbackForm(forms.Form):
    full_name = forms.CharField(
        label='Full name',
        max_length=120,
        widget=forms.TextInput(attrs={'autocomplete': 'name', 'placeholder': 'Your full name'}),
    )
    email = forms.EmailField(
        label='Email',
        max_length=150,
        widget=forms.EmailInput(attrs={'autocomplete': 'email', 'placeholder': 'you@example.com'}),
    )
    college_name = forms.CharField(
        label='College name',
        max_length=160,
        widget=forms.TextInput(attrs={'autocomplete': 'organization', 'placeholder': 'Your college'}),
    )
    message = forms.CharField(
        label='Feedback message',
        max_length=2000,
        widget=forms.Textarea(attrs={'placeholder': 'Share your feedback', 'rows': 3}),
    )


def index(request):
    """Professional public homepage showcasing Rise LMS & active college portals."""
    if request.user.is_authenticated and request.user.is_superuser:
        return redirect('super_admin_dashboard')

    if request.method == 'POST':
        feedback_form = PublicFeedbackForm(request.POST)
        if feedback_form.is_valid():
            data = feedback_form.cleaned_data
            SupportTicket.objects.create(
                college_id='FEEDBACK',
                sender_email=data['email'][:150],
                subject=f"Feedback: {data['full_name']} ({data['college_name']})"[:200],
                message=data['message'],
            )
            return redirect(f"{reverse('home')}?feedback=sent#feedback")
    else:
        feedback_form = PublicFeedbackForm()

    colleges = CollegeRegistry.objects.filter(is_active=True).order_by('college_id')
    announcements = PlatformAnnouncement.objects.filter(is_active=True)[:5]

    return render(request, 'home/public/index.html', {
        'colleges': colleges,
        'announcements': announcements,
        'feedback_form': feedback_form,
    })


def _authenticate_central_superuser(request, identifier, password):
    """Authenticate an active Central Super Admin by username or email."""
    user = authenticate(request, username=identifier, password=password)
    if user is None and '@' in identifier:
        matched_user = User.objects.filter(
            email__iexact=identifier, is_superuser=True, is_active=True
        ).first()
        if matched_user:
            user = authenticate(request, username=matched_user.username, password=password)
    if user is not None and user.is_active and user.is_superuser:
        return user
    return None


def _complete_college_login(request, college_id, slug, account_id, role, must_change_password):
    """Establish isolated session state for an authenticated college user."""
    if request.user.is_authenticated:
        logout(request)
    request.session.cycle_key()
    request.session.pop('super_admin_portal_mode', None)
    request.session.pop('pending_portal_choices', None)
    request.session[COLLEGE_SESSION_KEY] = account_id
    request.session[COLLEGE_ROLE_KEY] = role
    request.session['college_tenant_id'] = college_id
    if must_change_password:
        return redirect(f'/{slug}/password/change/')
    return redirect(f'/{slug}/dashboard/')


def unified_login(request):
    """Dropdownless single sign-in routing Main Super Admin & all colleges via O(1) index."""
    if request.user.is_authenticated and request.user.is_superuser:
        return redirect('super_admin_dashboard')

    session_account_id = request.session.get(COLLEGE_SESSION_KEY)
    session_tenant_id = request.session.get('college_tenant_id')
    if session_account_id and session_tenant_id:
        active_college = CollegeRegistry.objects.filter(college_id=session_tenant_id, is_active=True).first()
        if active_college and active_college.portal_ready and college_database_ready(active_college):
            alias = register_college_database(active_college)
            slug = college_url_slug(active_college.name)
            token = set_current_tenant(
                CollegeTenant(college_id=active_college.college_id, slug=slug, database_alias=alias)
            )
            try:
                still_valid = CollegeAccount.objects.filter(
                    id=session_account_id,
                    college__college_id=active_college.college_id,
                    college__is_active=True,
                    is_active=True,
                ).exists()
            finally:
                reset_current_tenant(token)
            if still_valid:
                return redirect(f'/{slug}/dashboard/')
        _clear_tenant_session(request.session)

    identifier = request.POST.get('identifier', '').strip()
    error = None
    portal_choices = []

    if request.method == 'POST' and request.POST.get('action') == 'choose_college':
        pending = request.session.get('pending_portal_choices') or {}
        chosen_cid = request.POST.get('college_id', '').strip()
        choice_map = pending.get('choices') or {}
        if pending.get('expires_at', 0) >= time.time() and chosen_cid in choice_map:
            chosen = choice_map[chosen_cid]
            return _complete_college_login(
                request,
                chosen_cid,
                chosen['slug'],
                chosen['account_id'],
                chosen['role'],
                chosen['must_change_password'],
            )
        request.session.pop('pending_portal_choices', None)
        error = 'Your login selection expired. Please sign in again.'
    elif request.method == 'POST':
        request.session.pop('pending_portal_choices', None)
        password = request.POST.get('password', '')
        if not identifier or not password:
            error = 'Please enter your login ID and password.'
        else:
            super_user = _authenticate_central_superuser(request, identifier, password)
            if super_user is not None:
                _clear_tenant_session(request.session)
                login(request, super_user)
                return redirect('super_admin_dashboard')

            keys = extract_identifier_keys(identifier)
            candidate_ids = (
                list(
                    TenantLoginIndex.objects.filter(identifier_key__in=keys, is_active=True)
                    .values_list('college_id', flat=True)
                    .distinct()
                )
                if keys
                else []
            )

            matches = []
            specific_error = None
            if candidate_ids:
                candidate_regs = list(
                    CollegeRegistry.objects.filter(college_id__in=candidate_ids, is_active=True)
                    .order_by('college_id')
                )
                for reg in candidate_regs:
                    if not reg.portal_ready or not college_database_ready(reg):
                        continue
                    alias = register_college_database(reg)
                    slug = college_url_slug(reg.name)
                    token = set_current_tenant(
                        CollegeTenant(college_id=reg.college_id, slug=slug, database_alias=alias)
                    )
                    try:
                        tenant_college = College.objects.filter(
                            college_id=reg.college_id, is_active=True
                        ).first()
                        account, auth_error = authenticate_college_account(
                            tenant_college, identifier, password
                        )
                    finally:
                        reset_current_tenant(token)

                    if account is not None:
                        matches.append((reg, slug, account))
                    elif auth_error and auth_error != 'Invalid credentials or inactive account.':
                        specific_error = auth_error

            if len(matches) == 1:
                reg, slug, account = matches[0]
                return _complete_college_login(
                    request,
                    reg.college_id,
                    slug,
                    account.id,
                    account.role,
                    account.must_change_password,
                )
            if len(matches) > 1:
                choices_session = {}
                for reg, slug, account in matches:
                    choices_session[reg.college_id] = {
                        'account_id': account.id,
                        'role': account.role,
                        'slug': slug,
                        'must_change_password': bool(account.must_change_password),
                    }
                    portal_choices.append({
                        'college_id': reg.college_id,
                        'name': reg.name,
                        'role': account.get_role_display(),
                    })
                request.session['pending_portal_choices'] = {
                    'choices': choices_session,
                    'expires_at': time.time() + 180,
                }
            else:
                error = specific_error or 'Invalid credentials or inactive account.'

    return render(request, 'home/public/login.html', {
        'identifier': identifier,
        'error': error,
        'portal_choices': portal_choices,
    })


def super_admin_login(request):
    if request.user.is_authenticated and request.user.is_superuser:
        return redirect('super_admin_dashboard')
    form = AuthenticationForm(request, data=request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.get_user()
        if not user.is_active or not user.is_superuser:
            form.add_error(None, 'Only an active Central Super Admin may sign in.')
        else:
            login(request, user)
            return redirect('super_admin_dashboard')
    return render(request, 'home/super_admin/login.html', {'form': form})


def super_admin_logout(request):
    for key in (COLLEGE_SESSION_KEY, COLLEGE_ROLE_KEY, 'college_tenant_id', 'super_admin_portal_mode'):
        request.session.pop(key, None)
    logout(request)
    return redirect('unified_login')


def _clear_tenant_session(session):
    for key in (COLLEGE_SESSION_KEY, COLLEGE_ROLE_KEY, 'college_tenant_id', 'super_admin_portal_mode'):
        session.pop(key, None)


@login_required
@user_passes_test(lambda user: user.is_active and user.is_superuser)
def super_admin_dashboard(request):
    colleges = list(CollegeRegistry.objects.all().order_by('college_id'))
    for college in colleges:
        college.college_admins = list_college_admins(college)
        active_admin = next((item for item in college.college_admins if item.get('is_active')), None)
        fallback_admin = active_admin or (college.college_admins[0] if college.college_admins else None)
        college.display_admin_email = college.admin_email or (fallback_admin['email'] if fallback_admin else '')
    logs = CollegeProvisioningLog.objects.all()[:10]
    tickets = SupportTicket.objects.filter(status='open')[:5]
    open_ticket_count = SupportTicket.objects.filter(status='open').count()
    announcements = PlatformAnnouncement.objects.filter(is_active=True)

    return render(request, 'home/super_admin/dashboard.html', {
        'colleges': colleges,
        'college_count': len(colleges),
        'active_college_count': sum(college.is_active for college in colleges),
        'ready_college_count': sum(
            college.is_active and college.portal_ready for college in colleges
        ),
        'super_admin_count': User.objects.filter(is_superuser=True, is_active=True).count(),
        'open_ticket_count': open_ticket_count,
        'logs': logs,
        'tickets': tickets,
        'announcements': announcements,
    })


@login_required
@user_passes_test(lambda user: user.is_active and user.is_superuser)
@require_POST
def super_admin_enter_college(request, pk):
    """Allow Central Super Admin to enter a college's Admin Dashboard with standard Admin flow."""
    reg = get_object_or_404(CollegeRegistry, pk=pk)
    if not reg.is_active or not reg.portal_ready:
        messages.error(request, 'Activate and complete provisioning for this college before entering its portal.')
        return redirect('super_admin_dashboard')

    alias = register_college_database(reg)
    if not college_database_ready(reg):
        messages.error(request, 'College database is not ready yet.')
        return redirect('super_admin_dashboard')

    slug = college_url_slug(reg.name)
    token = set_current_tenant(
        CollegeTenant(college_id=reg.college_id, slug=slug, database_alias=alias)
    )
    try:
        tenant_college = College.objects.filter(college_id=reg.college_id, is_active=True).first()
        admin_account = None
        if tenant_college is not None:
            admin_account = (
                CollegeAccount.objects.filter(
                    college=tenant_college,
                    role=CollegeAccount.Role.ADMIN,
                    is_active=True,
                )
                .order_by('id')
                .first()
            )
    finally:
        reset_current_tenant(token)

    if admin_account is None:
        messages.warning(
            request,
            f'Create or activate a College Admin account for {reg.name} to open its Admin Dashboard.',
        )
        return redirect('super_admin_create_college_admin', pk=reg.pk)

    request.session[COLLEGE_SESSION_KEY] = admin_account.id
    request.session[COLLEGE_ROLE_KEY] = CollegeAccount.Role.ADMIN
    request.session['college_tenant_id'] = reg.college_id
    request.session['super_admin_portal_mode'] = True
    return redirect(f'/{slug}/dashboard/')


@login_required
@user_passes_test(lambda user: user.is_active and user.is_superuser)
def super_admin_exit_college(request):
    """Return cleanly from a college Admin workspace back to the Central Super Admin Dashboard."""
    _clear_tenant_session(request.session)
    return redirect('super_admin_dashboard')


@login_required
@user_passes_test(lambda user: user.is_active and user.is_superuser)
def super_admin_provision_college(request):
    college_id = request.POST.get('college_id', request.GET.get('college_id', '')).strip()
    existing = CollegeRegistry.objects.filter(college_id=college_id).first() if college_id else None
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        is_active = request.POST.get('is_active') == 'on'

        if not name:
            messages.error(request, 'College name is required.')
        else:
            try:
                if not college_id:
                    college_id = next_college_id()
                res = provision_college(
                    college_id,
                    name,
                    creator_user=request.user,
                    is_active=is_active,
                )
                messages.info(
                    request,
                    f"College '{name}' is ready. Add its first College Admin to complete access setup."
                )
                return redirect(
                    'super_admin_create_college_admin',
                    pk=res['registry'].pk,
                )
            except Exception as e:
                messages.error(request, f"Provisioning failed: {e}")

    return render(request, 'home/super_admin/provision.html', {
        'college_id': college_id,
        'college_name': request.POST.get('name', existing.name if existing else ''),
        'college_is_active': (
            request.POST.get('is_active') == 'on'
            if request.method == 'POST'
            else existing.is_active if existing else True
        ),
    })


@login_required
@user_passes_test(lambda user: user.is_active and user.is_superuser)
def super_admin_edit_college(request, pk):
    college = get_object_or_404(CollegeRegistry, pk=pk)
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        is_active = request.POST.get('is_active') == 'on'
        try:
            update_college(college, name, is_active)
            messages.success(request, f'College "{name}" updated successfully.')
            return redirect('super_admin_dashboard')
        except ValueError as error:
            messages.error(request, str(error))
        except Exception:
            messages.error(
                request,
                'College update failed. Check the server logs and try again.',
            )

    return render(request, 'home/super_admin/college_edit.html', {
        'college': college,
        'college_name': request.POST.get('name', college.name),
        'college_is_active': (
            request.POST.get('is_active') == 'on'
            if request.method == 'POST'
            else college.is_active
        ),
    })


@login_required
@user_passes_test(lambda user: user.is_active and user.is_superuser)
@require_POST
def super_admin_toggle_college(request, pk):
    college = get_object_or_404(CollegeRegistry, pk=pk)
    if not college.is_active and not college.portal_ready:
        messages.error(request, "Complete college setup before activating its portal.")
        return redirect(f"/super-admin/provision/?college_id={college.college_id}")
    college.is_active = not college.is_active
    college.save(update_fields=['is_active'])
    status_str = "activated" if college.is_active else "suspended"
    messages.success(request, f"College {college.name} has been {status_str}.")
    return redirect('super_admin_dashboard')


@login_required
@user_passes_test(lambda user: user.is_active and user.is_superuser)
def super_admin_create_college_admin(request, pk):
    college = get_object_or_404(CollegeRegistry, pk=pk)
    if request.method == 'POST':
        admin_name = request.POST.get('admin_name', '').strip()
        admin_email = request.POST.get('admin_email', '').strip()
        password = request.POST.get('password', '')
        confirm_password = request.POST.get('confirm_password', '')
        is_active = request.POST.get('is_active') == 'on'
        try:
            result = create_college_admin(
                college,
                admin_name,
                admin_email,
                password,
                confirm_password,
                is_active,
                request.user,
            )
            messages.success(
                request,
                f"College Admin {result['admin_email']} saved for {college.name}.",
            )
            return redirect('super_admin_dashboard')
        except ValueError as error:
            messages.error(request, str(error))
        except Exception:
            messages.error(
                request,
                'Admin assignment failed. Check the server logs and try again.',
            )

    return render(request, 'home/super_admin/college_admin.html', {
        'college': college,
        'admin_name': request.POST.get('admin_name', ''),
        'admin_email': request.POST.get('admin_email', ''),
        'admin_is_active': (
            request.POST.get('is_active') == 'on'
            if request.method == 'POST'
            else True
        ),
    })


@login_required
@user_passes_test(lambda user: user.is_active and user.is_superuser)
def super_admin_edit_college_admin(request, pk, account_id):
    college = get_object_or_404(CollegeRegistry, pk=pk)
    admin = next(
        (
            item for item in list_college_admins(college)
            if item['id'] == account_id
        ),
        None,
    )
    if admin is None:
        messages.error(request, 'College Admin account was not found.')
        return redirect('super_admin_dashboard')

    admin_name = request.POST.get('admin_name', admin['full_name'])
    admin_email = request.POST.get('admin_email', admin['email'])
    admin_is_active = (
        request.POST.get('is_active') == 'on'
        if request.method == 'POST'
        else admin['is_active']
    )
    if request.method == 'POST':
        try:
            result = update_college_admin(
                college,
                account_id,
                admin_name,
                admin_email,
                request.POST.get('password', ''),
                request.POST.get('confirm_password', ''),
                admin_is_active,
                request.user,
            )
            messages.success(
                request,
                f"College Admin {result['admin_email']} updated for {college.name}.",
            )
            return redirect('super_admin_dashboard')
        except ValueError as error:
            messages.error(request, str(error))
        except Exception:
            messages.error(
                request,
                'Admin update failed. Check the server logs and try again.',
            )

    return render(request, 'home/super_admin/college_admin.html', {
        'college': college,
        'editing': True,
        'admin_name': admin_name,
        'admin_email': admin_email,
        'admin_is_active': admin_is_active,
    })


@login_required
@user_passes_test(lambda user: user.is_active and user.is_superuser)
def super_admin_tickets(request):
    tickets = SupportTicket.objects.all()
    return render(request, 'home/super_admin/tickets.html', {'tickets': tickets})
