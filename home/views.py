from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.models import User
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from .models import CollegeRegistry, CollegeProvisioningLog, PlatformAnnouncement, SupportTicket
from .services.provisioning import (
    create_college_admin,
    list_college_admins,
    next_college_id,
    provision_college,
    update_college,
    update_college_admin,
)


def index(request):
    """Professional public homepage showcasing Rise LMS & active college portals."""
    if request.user.is_authenticated and request.user.is_superuser:
        return redirect('super_admin_dashboard')

    colleges = CollegeRegistry.objects.filter(is_active=True).order_by('college_id')
    announcements = PlatformAnnouncement.objects.filter(is_active=True)[:5]

    return render(request, 'home/public/index.html', {
        'colleges': colleges,
        'announcements': announcements,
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
    logout(request)
    return redirect('super_admin_login')


@login_required
@user_passes_test(lambda user: user.is_active and user.is_superuser)
def super_admin_dashboard(request):
    colleges = list(CollegeRegistry.objects.all().order_by('college_id'))
    for college in colleges:
        college.college_admins = list_college_admins(college)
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
