import re
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from config.tenant_context import get_current_college_id, get_current_database_alias
from ..forms.academic import DepartmentForm, AcademicYearForm
from ..forms.account import AccountCreateForm, CollegeLoginForm, PasswordChangeForm
from ..models import (
    AcademicYear, College, CollegeAccount, Department, CourseEnrollment, CourseOffering,
    FacultyCourseAssignment, Semester, StudentProfile, Subject, Unit, LearningResource,
)
from ..permissions import (
    COLLEGE_ROLE_KEY, COLLEGE_SESSION_KEY, college_login_required, role_required,
)

def college_context():
    return get_object_or_404(College, college_id=get_current_college_id(), is_active=True)


def college_login(request):
    college = college_context()
    if request.session.get(COLLEGE_SESSION_KEY):
        return redirect('college_001:dashboard')
    form = CollegeLoginForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        identifier = form.cleaned_data['identifier'].strip()
        password = form.cleaned_data['password']
        digits_only = re.sub(r'\D', '', identifier)
        account = None
        for candidate in CollegeAccount.objects.filter(college=college, is_active=True):
            cand_phone = candidate.phone_number or getattr(getattr(candidate, 'student_profile', None), 'phone', '')
            cand_phone_digits = re.sub(r'\D', '', cand_phone) if cand_phone else ''
            phone_match = bool(cand_phone and (identifier == cand_phone or (digits_only and cand_phone_digits and digits_only == cand_phone_digits)))
            if (phone_match
                    or identifier == candidate.username
                    or identifier.lower() == candidate.email.lower()
                    or identifier == candidate.employee_id
                    or identifier == candidate.enrollment_number):
                if candidate.check_password(password):
                    account = candidate
                    break
        if account:
            if account.role == CollegeAccount.Role.STUDENT:
                profile = getattr(account, 'student_profile', None)
                if not profile:
                    form.add_error(None, 'Invalid credentials or student account is not enrolled in an active class.')
                    return render(request, 'shivaji_polytechnic_college/auth/login.html', {
                        'college': college, 'form': form,
                    })
                if profile.academic_year and not profile.academic_year.is_active:
                    form.add_error(None, f'Invalid login: Academic Batch {profile.academic_year.name} is currently closed.')
                    return render(request, 'shivaji_polytechnic_college/auth/login.html', {
                        'college': college, 'form': form,
                    })
                if not profile.semester or not profile.semester.is_open or not profile.semester.is_active:
                    open_sem = Semester.objects.filter(
                        college=college,
                        program_class=profile.program_class,
                        is_open=True,
                        is_active=True,
                    ).first()
                    if not open_sem and profile.department:
                        open_sem = Semester.objects.filter(
                            college=college,
                            program_class__program__department=profile.department,
                            is_open=True,
                            is_active=True,
                        ).first()
                    if not open_sem:
                        form.add_error(None, 'Invalid credentials or no active semester is currently open for your account.')
                        return render(request, 'shivaji_polytechnic_college/auth/login.html', {
                            'college': college, 'form': form,
                        })
                    profile.semester = open_sem
                    profile.program_class = open_sem.program_class
                    profile.save(update_fields=['semester', 'program_class'])

            request.session.cycle_key()
            request.session[COLLEGE_SESSION_KEY] = account.id
            request.session[COLLEGE_ROLE_KEY] = account.role
            request.session['college_tenant_id'] = get_current_college_id()
            if account.must_change_password:
                return redirect('college_001:password_change')
            return redirect('college_001:dashboard')
        form.add_error(None, 'Invalid credentials or inactive account.')
    return render(request, 'shivaji_polytechnic_college/auth/login.html', {
        'college': college, 'form': form,
    })


@college_login_required
def college_logout(request):
    for key in (COLLEGE_SESSION_KEY, COLLEGE_ROLE_KEY, 'college_tenant_id'):
        request.session.pop(key, None)
    return redirect('college_001:college_login')


@college_login_required
def dashboard(request):
    college = college_context()
    account_id = request.session[COLLEGE_SESSION_KEY]
    account = get_object_or_404(CollegeAccount, id=account_id, college=college, is_active=True)
    if account.must_change_password:
        return redirect('college_001:password_change')
    role = request.session[COLLEGE_ROLE_KEY]
    context = {'account': account, 'role': role, 'college': college}

    if role == CollegeAccount.Role.ADMIN:
        dept_form = DepartmentForm(college=college)
        year_form = AcademicYearForm(college=college)
        staff_form = AccountCreateForm()
        staff_form.fields['department'].queryset = Department.objects.filter(college=college)
        staff_form.fields['role'].choices = [c for c in staff_form.fields['role'].choices if c[0] != CollegeAccount.Role.STUDENT]

        if request.method == 'POST':
            action = request.POST.get('action')
            if action == 'create_department':
                dept_form = DepartmentForm(request.POST, college=college)
                if dept_form.is_valid():
                    dept_obj = dept_form.save(commit=False)
                    dept_obj.college = college
                    dept_obj.save()
                    messages.success(request, f'Department "{dept_obj.name}" ({dept_obj.code}) created successfully.')
                    return redirect('college_001:dashboard')
            elif action == 'create_academic_year':
                year_form = AcademicYearForm(request.POST, college=college)
                if year_form.is_valid():
                    year_obj = year_form.save(commit=False)
                    year_obj.college = college
                    with transaction.atomic(using=get_current_database_alias()):
                        if year_obj.is_current:
                            AcademicYear.objects.filter(college=college, is_current=True).update(is_current=False)
                        year_obj.save()
                    messages.success(request, f'Academic Year "{year_obj.name}" created successfully.')
                    return redirect('college_001:dashboard')
            elif action == 'create_staff':
                staff_form = AccountCreateForm(request.POST)
                staff_form.fields['department'].queryset = Department.objects.filter(college=college)
                staff_form.fields['role'].choices = [c for c in staff_form.fields['role'].choices if c[0] != CollegeAccount.Role.STUDENT]
                if staff_form.is_valid():
                    try:
                        with transaction.atomic(using=get_current_database_alias()):
                            staff_acc = staff_form.save(commit=False)
                            staff_acc.college = college
                            base = staff_acc.username
                            counter = 1
                            while CollegeAccount.objects.filter(college=college, username=staff_acc.username).exists():
                                staff_acc.username = f"{base}{counter}"
                                counter += 1
                            staff_acc.save(using=get_current_database_alias())
                        messages.success(request, f'Staff member "{staff_acc.full_name}" ({staff_acc.get_role_display()}) created.')
                        return redirect('college_001:dashboard')
                    except IntegrityError:
                        staff_form.add_error(None, 'A user with this email or phone number already exists.')

        all_academic_years = list(AcademicYear.objects.filter(college=college).order_by('-starts_on', '-id'))
        active_years = [y for y in all_academic_years if y.is_active]
        active_year = next((y for y in active_years if y.is_current), active_years[0] if active_years else None)
        departments_list = list(Department.objects.filter(college=college).select_related('hod'))
        all_open_sems = list(Semester.objects.filter(college=college, is_open=True).select_related('program_class__program__department'))
        all_sems = list(Semester.objects.filter(college=college).select_related('program_class__program__department').order_by('number'))

        for dept in departments_list:
            dept.open_semesters = [s for s in all_open_sems if s.program_class.program.department_id == dept.id]
            dept.all_semesters = [s for s in all_sems if s.program_class.program.department_id == dept.id]
            dept.faculty_count = CollegeAccount.objects.filter(college=college, department=dept, role=CollegeAccount.Role.FACULTY).count()
            dept.student_count = StudentProfile.objects.filter(account__college=college, department=dept).count()
            dept.subjects_count = Subject.objects.filter(college=college, department=dept).count()

        staff_members = list(CollegeAccount.objects.filter(college=college).exclude(
            role=CollegeAccount.Role.STUDENT
        ).select_related('department').order_by('role', 'full_name'))

        context.update({
            'accounts': CollegeAccount.objects.filter(college=college).count(),
            'departments': len(departments_list),
            'departments_list': departments_list,
            'courses': CourseOffering.objects.filter(college=college, is_active=True).count(),
            'faculty_count': CollegeAccount.objects.filter(college=college, role=CollegeAccount.Role.FACULTY).count(),
            'hod_count': CollegeAccount.objects.filter(college=college, role=CollegeAccount.Role.HOD).count(),
            'students_count': StudentProfile.objects.filter(account__college=college).count(),
            'active_year': active_year,
            'active_years': active_years,
            'academic_years': all_academic_years,
            'staff_members': staff_members,
            'open_semesters_count': len(all_open_sems),
            'total_semesters_count': len(all_sems),
            'subjects_count': Subject.objects.filter(college=college).count(),
            'dept_form': dept_form,
            'year_form': year_form,
            'staff_form': staff_form,
        })
    elif role == CollegeAccount.Role.HOD:
        dept = account.department
        context.update({
            'department': dept,
            'faculty': CollegeAccount.objects.filter(
                college=college, department=dept,
                role=CollegeAccount.Role.FACULTY, is_active=True,
            ).count(),
            'students': StudentProfile.objects.filter(
                account__college=college, department=dept,
                account__is_active=True,
            ).count(),
            'courses_count': CourseOffering.objects.filter(college=college, department=dept).count(),
            'open_semesters_count': Semester.objects.filter(
                college=college, program_class__program__department=dept, is_open=True
            ).count(),
        })
    elif role == CollegeAccount.Role.FACULTY:
        assigned_courses = CourseOffering.objects.filter(
            college=college, faculty_assignments__faculty=account, is_active=True
        ).select_related('department', 'semester').distinct()
        context.update({
            'courses': assigned_courses.count(),
            'courses_list': assigned_courses[:6],
        })
    elif role == CollegeAccount.Role.STUDENT:
        profile = StudentProfile.objects.filter(
            account=account
        ).select_related('department', 'program_class', 'academic_year', 'semester', 'division').first()

        if request.method == 'POST' and request.POST.get('action') == 'update_student_profile':
            new_name = request.POST.get('full_name', '').strip()
            current_pw = request.POST.get('current_password', '').strip()
            new_pw = request.POST.get('new_password', '').strip()
            updated_fields = []
            if new_name and new_name != account.full_name:
                account.full_name = new_name
                updated_fields.append('full_name')
            if new_pw:
                if not current_pw or not account.check_password(current_pw):
                    messages.error(request, 'Current password is incorrect. Password was not changed.')
                    return redirect('college_001:dashboard')
                if len(new_pw) < 4:
                    messages.error(request, 'New password must be at least 4 characters long.')
                    return redirect('college_001:dashboard')
                account.set_password(new_pw)
                account.visible_password = new_pw
                account.must_change_password = False
                updated_fields.extend(['password', 'visible_password', 'must_change_password'])
            if updated_fields:
                updated_fields.append('updated_at')
                account.save(update_fields=updated_fields)
                messages.success(request, 'Your profile and password have been updated.')
            else:
                messages.info(request, 'No changes made to your profile.')
            return redirect('college_001:dashboard')

        courses_list = []
        if profile and profile.semester:
            CourseOffering.objects.filter(college=college, status='draft').update(status='published')
            offerings_qs = CourseOffering.objects.filter(
                college=college,
                semester=profile.semester,
                status=CourseOffering.Status.PUBLISHED,
                is_active=True,
            )
            if profile.academic_year:
                offerings_qs = offerings_qs.filter(academic_year=profile.academic_year)
            if profile.department:
                offerings_qs = offerings_qs.filter(department=profile.department)
            offerings = offerings_qs.select_related('subject', 'department')
            for off in offerings:
                units_count = Unit.objects.filter(offering=off, is_active=True).count()
                resources_count = LearningResource.objects.filter(offering=off).count()
                fac_assignments = FacultyCourseAssignment.objects.filter(offering=off).select_related('faculty')
                faculty_names = [fa.faculty.full_name for fa in fac_assignments]
                if off.faculty_owner_id:
                    owner = CollegeAccount.objects.filter(id=off.faculty_owner_id).first()
                    if owner and owner.full_name not in faculty_names:
                        faculty_names.insert(0, owner.full_name)

                courses_list.append({
                    'offering': off,
                    'subject': off.subject,
                    'faculty_names': ", ".join(faculty_names) if faculty_names else "Faculty Assigned",
                    'units_count': units_count,
                    'resources_count': resources_count,
                })

        context.update({
            'profile': profile,
            'academic_year': profile.academic_year if profile else None,
            'current_semester': profile.semester if profile else None,
            'department': profile.department if profile else None,
            'division': profile.division if profile else None,
            'courses_list': courses_list,
            'courses_count': len(courses_list),
        })
    return render(request, f'shivaji_polytechnic_college/dashboards/{role}.html', context)


@role_required(CollegeAccount.Role.ADMIN)
def account_management(request):
    college = college_context()
    if request.method == 'POST':
        form = AccountCreateForm(request.POST)
        form.fields['department'].queryset = Department.objects.filter(college=college)
        form.fields['role'].choices = [
            choice for choice in form.fields['role'].choices
            if choice[0] != CollegeAccount.Role.STUDENT
        ]
        if form.is_valid():
            account = form.save(commit=False)
            account.college = college
            account.save()
            messages.success(request, 'Account created successfully.')
            return redirect('college_001:account_management')
    else:
        form = AccountCreateForm()
        form.fields['department'].queryset = Department.objects.filter(college=college)
        form.fields['role'].choices = [
            choice for choice in form.fields['role'].choices
            if choice[0] != CollegeAccount.Role.STUDENT
        ]
    accounts = CollegeAccount.objects.filter(college=college).select_related(
        'department'
    ).order_by('role', 'full_name')
    return render(request, 'shivaji_polytechnic_college/admin/accounts.html', {
        'college': college, 'form': form, 'accounts': accounts,
    })


@role_required(CollegeAccount.Role.ADMIN)
@require_POST
def toggle_account(request, account_id):
    college = college_context()
    account = get_object_or_404(CollegeAccount, id=account_id, college=college)
    account.is_active = not account.is_active
    account.save(update_fields=['is_active', 'updated_at'])
    messages.success(request, f'{account.full_name} has been {"activated" if account.is_active else "deactivated"}.')
    return redirect('college_001:account_management')


@college_login_required
def password_change(request):
    college = college_context()
    account = get_object_or_404(
        CollegeAccount, id=request.session[COLLEGE_SESSION_KEY], college=college, is_active=True
    )
    form = PasswordChangeForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        if not account.check_password(form.cleaned_data['current_password']):
            form.add_error('current_password', 'Current password is incorrect.')
        else:
            new_pw = form.cleaned_data['new_password']
            account.set_password(new_pw)
            account.visible_password = new_pw
            account.must_change_password = False
            account.save(update_fields=['password', 'visible_password', 'must_change_password', 'updated_at'])
            messages.success(request, 'Password changed securely.')
            return redirect('college_001:dashboard')
    return render(request, 'shivaji_polytechnic_college/auth/password_change.html', {
        'college': college, 'account': account, 'role': account.role, 'form': form
    })


@college_login_required
@require_POST
def change_staff_password(request, account_id):
    college = college_context()
    current_acc = get_object_or_404(
        CollegeAccount, id=request.session[COLLEGE_SESSION_KEY], college=college, is_active=True
    )
    target_acc = get_object_or_404(CollegeAccount, id=account_id, college=college)

    can_change = False
    if current_acc.role == CollegeAccount.Role.ADMIN:
        can_change = True
    elif current_acc.role == CollegeAccount.Role.HOD and target_acc.role in (CollegeAccount.Role.FACULTY, CollegeAccount.Role.STUDENT) and target_acc.department_id == current_acc.department_id:
        can_change = True
    elif current_acc.id == target_acc.id:
        can_change = True

    if not can_change:
        raise PermissionDenied("You do not have permission to change this user's password.")

    new_password = request.POST.get('new_password', '').strip()
    if not new_password or len(new_password) < 4:
        messages.error(request, 'New password must be at least 4 characters long.')
    else:
        target_acc.set_password(new_password)
        target_acc.visible_password = new_password
        target_acc.must_change_password = False
        target_acc.save(update_fields=['password', 'visible_password', 'must_change_password', 'updated_at'])
        ident = target_acc.enrollment_number or target_acc.username or target_acc.phone_number
        messages.success(request, f'Password for "{target_acc.full_name}" ({ident}) was updated successfully.')

    referer = request.META.get('HTTP_REFERER')
    if referer:
        return redirect(referer)
    return redirect('college_001:dashboard')

