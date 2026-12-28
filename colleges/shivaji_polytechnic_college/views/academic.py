import re
from django import forms
from django.forms import HiddenInput
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from datetime import timedelta
from django.utils import timezone
from django.views.decorators.http import require_POST
from config.tenant_context import get_current_college_id, get_current_database_alias

from ..forms.academic import (
    AcademicYearForm, DepartmentForm, DivisionForm, HODAssignmentForm,
    ProgramClassForm, ProgramForm, SemesterForm, StudentRegistrationForm,
    SubjectForm, OfferingForm,
)
from ..forms.account import AccountCreateForm
from ..models import (
    AcademicYear, College, CollegeAccount, CourseEnrollment, CourseOffering,
    Department, Division, FacultyCourseAssignment, Program, ProgramClass,
    Semester, StudentProfile, StudentTermEnrollment, Subject,
    StudentImportPreview,
)
from ..permissions import COLLEGE_SESSION_KEY, role_required, college_login_required
from ..services.academic import (
    attach_unassigned_division_students_to_semester,
    bulk_update_semester_status,
    create_students,
    ensure_department_semesters,
    ensure_subject_offering,
    ensure_subject_offerings,
    list_division_students,
    list_roll_forward_sources,
    normalize_division_name,
    parse_student_workbook,
    roll_forward_students_to_semester,
    sync_semester_offerings_and_enrollments,
)


def _handle_division_upload_post(request, college, target_year, dept, target_div):
    """Handle one-time Excel student upload directly at the Division level."""
    if not (target_year and target_year.is_active):
        messages.error(request, 'Academic batch must be open to upload students.')
        return
    upload = request.FILES.get('student_file')
    if not upload or upload.size > 5 * 1024 * 1024:
        messages.error(request, 'Please upload a valid Excel workbook (.xlsx) up to 5 MB.')
        return
    ensure_department_semesters(college, dept)
    active_sem = (
        Semester.objects.filter(
            college=college,
            program_class__program__department=dept,
            is_open=True,
            is_active=True,
        )
        .order_by('number')
        .first()
    )
    pclass = (
        target_div.program_class
        if target_div
        else (
            active_sem.program_class
            if active_sem
            else ProgramClass.objects.filter(college=college, program__department=dept).order_by('sequence', 'id').first()
        )
    )
    if not pclass:
        messages.error(request, 'No academic class is configured for this department yet.')
        return
    rows, errs = parse_student_workbook(
        upload,
        college,
        dept,
        default_program_class_id=pclass.id,
        default_academic_year_id=target_year.id,
        default_semester_id=active_sem.id if active_sem else None,
        default_division_id=target_div.id if target_div else None,
    )
    if errs:
        for err in errs[:3]:
            messages.error(request, err)
    elif rows:
        temp_pw = request.POST.get('temporary_password', '').strip() or 'Pass@1470'
        create_students(rows, college, dept, temp_pw)
        if active_sem:
            messages.success(
                request,
                f'Uploaded {len(rows)} student(s) to {target_div.name if target_div else "Class"} '
                f'and auto-enrolled them in active {active_sem.name}.',
            )
        else:
            messages.success(
                request,
                f'Uploaded {len(rows)} student(s) to {target_div.name if target_div else "Class"}. '
                f'They will attach automatically when you open a semester.',
            )


def _handle_roll_forward_post(
    request, college, target_year, target_dept, target_sem, target_div, allowed_dept=None
):
    """Parse source_key and carry forward existing students with preserved logins & history."""
    if not (target_year and target_year.is_active and target_sem and target_sem.is_open):
        messages.error(request, 'Target semester must be open in an active batch to carry forward students.')
        return
    source_key = (request.POST.get('source_key') or '').strip()
    parts = source_key.split(':')
    if len(parts) != 4 or not all(p.isdigit() for p in parts):
        messages.error(request, 'Please select a valid source semester to carry forward from.')
        return
    src_year_id, src_dept_id, src_sem_id, src_div_id = map(int, parts)
    if allowed_dept is not None and src_dept_id != allowed_dept.id:
        messages.error(request, 'You can only carry forward students from your own department.')
        return
    src_year = AcademicYear.objects.filter(id=src_year_id, college=college).first()
    src_dept = Department.objects.filter(id=src_dept_id, college=college).first()
    src_sem = Semester.objects.filter(id=src_sem_id, college=college).first()
    src_div = Division.objects.filter(id=src_div_id, college=college).first() if src_div_id else None
    if not (src_year and src_dept and src_sem):
        messages.error(request, 'Selected source semester could not be found.')
        return
    moved, skipped = roll_forward_students_to_semester(
        college,
        src_year,
        src_dept,
        src_sem,
        target_year,
        target_dept,
        target_sem,
        target_division=target_div,
        source_division=src_div,
    )
    if moved:
        extra = f' ({skipped} already enrolled skipped.)' if skipped else ''
        messages.success(
            request,
            f'Carried forward {moved} student(s) from {src_sem.name} to {target_sem.name} '
            f'with existing logins, passwords, and {src_sem.name} history preserved.{extra}',
        )
    elif skipped:
        messages.info(request, f'All {skipped} student(s) from {src_sem.name} are already enrolled in {target_sem.name}.')
    else:
        messages.warning(request, 'No active students were found in the selected source semester.')


FORM_CONFIG = {
    'department': (DepartmentForm, Department, 'Departments'),
    'academic_year': (AcademicYearForm, AcademicYear, 'Academic Years'),
    'program': (ProgramForm, Program, 'Programs'),
    'program_class': (ProgramClassForm, ProgramClass, 'Classes'),
    'semester': (SemesterForm, Semester, 'Semesters'),
    'division': (DivisionForm, Division, 'Divisions'),
    'subject': (SubjectForm, Subject, 'Subjects'),
    'hod_assignment': (HODAssignmentForm, Department, 'HOD Assignments'),
}


def get_college():
    return get_object_or_404(College, college_id=get_current_college_id(), is_active=True)


def _division_student_count(college, dept, academic_year, division=None):
    """Count distinct students belonging to a division (current or historical)."""
    term_qs = StudentTermEnrollment.objects.filter(college=college, department=dept)
    cur_qs = StudentProfile.objects.filter(account__college=college, department=dept)
    if academic_year:
        term_qs = term_qs.filter(academic_year=academic_year)
        cur_qs = cur_qs.filter(academic_year=academic_year)
    if division is not None:
        term_qs = term_qs.filter(division=division)
        cur_qs = cur_qs.filter(division=division)
    else:
        term_qs = term_qs.filter(division__isnull=True)
        cur_qs = cur_qs.filter(division__isnull=True)
    ids = set(term_qs.values_list('student_profile_id', flat=True))
    ids.update(cur_qs.values_list('id', flat=True))
    return len(ids)


def _load_semester_workspace_data(
    college, curriculum_dept, curriculum_year, curriculum_sem, curriculum_division, is_single_class
):
    """Load students (including historical/promoted), subjects, and offerings for a semester."""
    term_qs = StudentTermEnrollment.objects.filter(
        college=college, department=curriculum_dept, semester=curriculum_sem,
    )
    cur_qs = StudentProfile.objects.filter(
        account__college=college, department=curriculum_dept, semester=curriculum_sem,
    )
    if curriculum_year:
        term_qs = term_qs.filter(academic_year=curriculum_year)
        cur_qs = cur_qs.filter(academic_year=curriculum_year)
    if curriculum_division:
        term_qs = term_qs.filter(division=curriculum_division)
        cur_qs = cur_qs.filter(division=curriculum_division)
    elif is_single_class:
        term_qs = term_qs.filter(division__isnull=True)
        cur_qs = cur_qs.filter(division__isnull=True)

    student_ids = set(term_qs.values_list('student_profile_id', flat=True))
    student_ids.update(cur_qs.values_list('id', flat=True))

    curriculum_students = list(
        StudentProfile.objects.filter(id__in=student_ids)
        .select_related('account', 'division')
        .order_by('-id')
    )
    curriculum_subjects = list(
        Subject.objects.filter(
            college=college, department=curriculum_dept, semester=curriculum_sem
        ).order_by('name', 'code')
    )
    offerings_qs = CourseOffering.objects.filter(
        college=college, department=curriculum_dept, semester=curriculum_sem,
    )
    if curriculum_year:
        offerings_qs = offerings_qs.filter(
            Q(academic_year=curriculum_year) | Q(academic_year__isnull=True)
        )
    curriculum_offerings = list(offerings_qs.prefetch_related('faculty_assignments__faculty'))
    offerings_by_subject = {}
    for off in curriculum_offerings:
        if off.subject_id:
            offerings_by_subject.setdefault(off.subject_id, []).append(off)
    for subj in curriculum_subjects:
        sub_offs = offerings_by_subject.get(subj.id, [])
        subj.offerings = sub_offs
        th_code = subj.code
        pr_code = f"{subj.code}-PR"
        subj.offering_th = next((o for o in sub_offs if o.code == th_code), sub_offs[0] if sub_offs else None)
        subj.offering_pr = next((o for o in sub_offs if o.code == pr_code), None)
    return curriculum_students, curriculum_subjects, curriculum_offerings


@role_required(CollegeAccount.Role.ADMIN)
def admin_academics(request):
    college = get_college()
    selected = request.POST.get('entity') if request.method == 'POST' else None
    active_form = None
    if selected in FORM_CONFIG:
        form_class, model, label = FORM_CONFIG[selected]
        if selected == 'hod_assignment':
            department_id = request.POST.get('department_id')
            instance = get_object_or_404(Department, id=department_id, college=college)
        else:
            record_id = request.POST.get('record_id')
            instance = get_object_or_404(
                model, id=record_id, college=college
            ) if record_id else None
        active_form = form_class(request.POST, college=college, instance=instance)
        if active_form.is_valid():
            record = active_form.save(commit=False)
            if selected != 'hod_assignment':
                record.college = college
            with transaction.atomic(using=get_current_database_alias()):
                if selected == 'academic_year' and record.is_current:
                    AcademicYear.objects.filter(college=college, is_current=True).update(is_current=False)
                record.save()
            messages.success(request, f'{label} updated.' if instance else f'{label} created.')
            return redirect('college_001:admin_academics')
    departments = list(Department.objects.filter(college=college).select_related('hod'))
    forms = {
        key: form_class(college=college)
        for key, (form_class, _, _) in FORM_CONFIG.items()
        if key != 'hod_assignment'
    }

    staff_form = AccountCreateForm(request.POST if selected == 'staff' else None)
    staff_form.fields['department'].queryset = Department.objects.filter(college=college)
    staff_form.fields['role'].choices = [
        c for c in staff_form.fields['role'].choices if c[0] != CollegeAccount.Role.STUDENT
    ]
    if 'enrollment_number' in staff_form.fields:
        staff_form.fields['enrollment_number'].required = False
        staff_form.fields['enrollment_number'].widget = HiddenInput()
    if selected == 'staff':
        if staff_form.is_valid():
            try:
                with transaction.atomic(using=get_current_database_alias()):
                    staff_account = staff_form.save(commit=False)
                    staff_account.college = college
                    base = staff_account.username
                    counter = 1
                    while CollegeAccount.objects.filter(college=college, username=staff_account.username).exists():
                        staff_account.username = f"{base}{counter}"
                        counter += 1
                    staff_account.save(using=get_current_database_alias())
                messages.success(request, f'Staff member "{staff_account.full_name}" ({staff_account.get_role_display()}) created successfully.')
                return redirect('college_001:admin_academics')
            except IntegrityError:
                staff_form.add_error(None, 'A staff member with this email or phone number already exists.')
                active_form = staff_form
        else:
            active_form = staff_form

    admin_import_errors = []
    admin_import_preview = None
    admin_import_batch = None
    if request.method == 'POST':
        action = request.POST.get('action')
        year_id = request.POST.get('academic_year_id')
        dept_id = request.POST.get('department_id')
        div_id = request.POST.get('division_id')
        semester_id = request.POST.get('semester_id')
        
        # Check if target year is closed for modifications
        target_year = AcademicYear.objects.filter(id=year_id, college=college).first() if year_id else None
        guarded_actions = (
            'create_division_inline',
            'create_subject_inline',
            'assign_teacher_inline',
            'direct_upload_students',
            'division_upload_students',
            'roll_forward_students',
        )
        if target_year and not target_year.is_active and action in guarded_actions:
            messages.error(request, f'Academic Year "{target_year.name}" is closed (read-only). Creating or modifying records is disabled.')
            redir = f"{request.path}?year_id={year_id}&dept_id={dept_id or ''}"
            if div_id:
                redir += f"&division_id={div_id}"
            if semester_id:
                redir += f"&semester_id={semester_id}"
            return redirect(redir)

        if action == 'create_division_inline':
            div_name = request.POST.get('division_name', '').strip()
            dept = get_object_or_404(Department, id=dept_id, college=college) if dept_id else None
            if dept:
                ensure_department_semesters(college, dept)
            pclass_id = request.POST.get('program_class_id')
            if pclass_id:
                pclass = ProgramClass.objects.filter(id=pclass_id, college=college).first()
            else:
                pclass = ProgramClass.objects.filter(college=college, program__department=dept).order_by('sequence', 'id').first() if dept else None

            formatted_name = normalize_division_name(div_name)
            if not target_year:
                messages.error(request, 'Please select an active academic batch first.')
                return redirect(f"{request.path}?view=years")
            if formatted_name and pclass:
                existing = Division.objects.filter(
                    college=college,
                    program_class__program__department=dept if dept else pclass.program.department,
                    academic_year=target_year,
                    name__iexact=formatted_name
                ).exists()
                if existing:
                    messages.warning(request, f'"{formatted_name}" already exists for {dept.name if dept else pclass.name} in batch {target_year.name}.')
                else:
                    Division.objects.create(
                        college=college, program_class=pclass, academic_year=target_year, name=formatted_name,
                        is_active=True
                    )
                    messages.success(request, f'"{formatted_name}" created for {dept.code if dept else pclass.name} ({target_year.name}) with semesters ready.')
            return redirect(f"{request.path}?year_id={target_year.id}&dept_id={dept_id or ''}")

        elif action == 'create_subject_inline':
            code = request.POST.get('code', '').strip().upper()
            name = request.POST.get('name', '').strip()
            credits_val = int(request.POST.get('credits', '0') or 0)
            has_theory = 'has_theory' in request.POST
            has_practical = 'has_practical' in request.POST
            if not has_theory and not has_practical:
                has_theory = True
            sem = get_object_or_404(Semester, id=semester_id, college=college)
            dept = get_object_or_404(Department, id=dept_id, college=college)
            if code and name:
                subject, created = Subject.objects.get_or_create(
                    college=college, program_class=sem.program_class, semester=sem, code=code,
                    defaults={'name': name, 'credits': credits_val, 'department': dept, 'has_theory': has_theory, 'has_practical': has_practical, 'is_active': True}
                )
                if not created:
                    subject.name = name
                    subject.credits = credits_val
                    subject.has_theory = has_theory
                    subject.has_practical = has_practical
                    subject.save(update_fields=['name', 'credits', 'has_theory', 'has_practical'])
                ensure_subject_offerings(college, subject, sem, target_year)
                messages.success(request, f'Subject "{code} - {name}" created for {sem.name}.')
            redir = f"{request.path}?year_id={target_year.id if target_year else ''}&dept_id={dept.id}"
            if div_id:
                redir += f"&division_id={div_id}"
            redir += f"&semester_id={sem.id}"
            return redirect(redir)

        elif action == 'assign_teacher_inline':
            sub_id = request.POST.get('subject_id')
            fac_id_th = request.POST.get('faculty_id_th') or request.POST.get('faculty_id')
            same_teacher = request.POST.get('same_teacher') == 'on'
            fac_id_pr = request.POST.get('faculty_id_pr')
            if same_teacher or not fac_id_pr:
                fac_id_pr = fac_id_th

            subject = get_object_or_404(Subject, id=sub_id, college=college)
            teacher_th = get_object_or_404(CollegeAccount, id=fac_id_th, college=college, role=CollegeAccount.Role.FACULTY) if fac_id_th else None
            teacher_pr = get_object_or_404(CollegeAccount, id=fac_id_pr, college=college, role=CollegeAccount.Role.FACULTY) if fac_id_pr else teacher_th
            sem = subject.semester
            dept = subject.department
            current_admin = CollegeAccount.objects.get(id=request.session[COLLEGE_SESSION_KEY])

            if subject and teacher_th and sem:
                with transaction.atomic(using=get_current_database_alias()):
                    ensure_subject_offerings(
                        college, subject, sem, target_year,
                        faculty_owner_id_th=teacher_th.id,
                        faculty_owner_id_pr=teacher_pr.id if teacher_pr else teacher_th.id,
                        assigned_by=current_admin,
                    )
                messages.success(request, f'Teachers assigned to "{subject.code} - {subject.name}".')
            else:
                messages.error(request, 'Please select both a valid subject and faculty teacher.')
            redir = f"{request.path}?year_id={target_year.id if target_year else ''}&dept_id={dept.id}"
            if div_id:
                redir += f"&division_id={div_id}"
            redir += f"&semester_id={sem.id}"
            return redirect(redir)

        elif action == 'direct_upload_students':
            upload = request.FILES.get('student_file')
            dept = get_object_or_404(Department, id=dept_id, college=college)
            sem = get_object_or_404(Semester, id=semester_id, college=college)
            actual_div_id = int(div_id) if div_id and div_id.isdigit() else None
            if not upload or upload.size > 5 * 1024 * 1024:
                messages.error(request, 'Please upload a valid Excel workbook (.xlsx) up to 5 MB.')
            else:
                rows, errs = parse_student_workbook(
                    upload, college, dept,
                    default_program_class_id=sem.program_class_id,
                    default_academic_year_id=target_year.id if target_year else None,
                    default_semester_id=sem.id,
                    default_division_id=actual_div_id,
                )
                if errs:
                    for err in errs[:3]:
                        messages.error(request, err)
                elif rows:
                    temp_pw = request.POST.get('temporary_password', '').strip() or 'Pass@1470'
                    create_students(rows, college, dept, temp_pw)
                    messages.success(request, f'Successfully imported {len(rows)} students into {dept.name} ({sem.name}).')
            redir = f"{request.path}?year_id={target_year.id if target_year else ''}&dept_id={dept.id}"
            if div_id:
                redir += f"&division_id={div_id}"
            redir += f"&semester_id={sem.id}"
            return redirect(redir)

        elif action == 'division_upload_students':
            dept = get_object_or_404(Department, id=dept_id, college=college)
            target_div = (
                Division.objects.filter(id=int(div_id), college=college).first()
                if div_id and div_id.isdigit()
                else None
            )
            _handle_division_upload_post(request, college, target_year, dept, target_div)
            redir = f"{request.path}?year_id={target_year.id if target_year else ''}&dept_id={dept.id}"
            if div_id:
                redir += f"&division_id={div_id}"
            return redirect(redir)

        elif action == 'roll_forward_students':
            dept = get_object_or_404(Department, id=dept_id, college=college)
            sem = get_object_or_404(Semester, id=semester_id, college=college)
            target_div = (
                Division.objects.filter(id=int(div_id), college=college).first()
                if div_id and div_id.isdigit()
                else None
            )
            _handle_roll_forward_post(request, college, target_year, dept, sem, target_div)
            redir = f"{request.path}?year_id={target_year.id if target_year else ''}&dept_id={dept.id}"
            if div_id:
                redir += f"&division_id={div_id}"
            redir += f"&semester_id={sem.id}"
            return redirect(redir)

    if request.method == 'POST' and request.POST.get('action') == 'admin_preview_import':
        upload = request.FILES.get('student_file')
        dept_id = request.POST.get('department_id')
        dept = get_object_or_404(Department, id=dept_id, college=college) if dept_id else None
        if not upload or upload.size > 5 * 1024 * 1024:
            admin_import_errors = ['Upload an Excel workbook (.xlsx) no larger than 5 MB.']
        elif not dept:
            admin_import_errors = ['Please select a department for the student roster.']
        else:
            rows, admin_import_errors = parse_student_workbook(
                upload, college, dept,
                default_program_class_id=request.POST.get('program_class_id'),
                default_academic_year_id=request.POST.get('academic_year_id'),
                default_semester_id=request.POST.get('semester_id'),
                default_division_id=request.POST.get('division_id'),
            )
            admin_import_preview = rows
            if rows:
                admin_import_batch = StudentImportPreview.objects.create(
                    college=college, created_by=CollegeAccount.objects.get(id=request.session[COLLEGE_SESSION_KEY]),
                    rows=rows, expires_at=timezone.now() + timedelta(minutes=30),
                )
    if request.method == 'POST' and request.POST.get('action') == 'admin_confirm_import':
        batch_id = request.POST.get('batch_id')
        admin_import_batch = StudentImportPreview.objects.filter(
            id=batch_id, college=college, expires_at__gt=timezone.now()
        ).first()
        dept_id = request.POST.get('department_id')
        dept = get_object_or_404(Department, id=dept_id, college=college) if dept_id else None
        if admin_import_batch and dept:
            temp_pw = request.POST.get('temporary_password', '').strip() or 'Pass@1470'
            create_students(admin_import_batch.rows, college, dept, temp_pw)
            count = len(admin_import_batch.rows)
            admin_import_batch.delete()
            messages.success(request, f'Successfully imported {count} students into {dept.name}.')
            return redirect('college_001:admin_academics')

    academics = {
        'department': departments,
        'academic_year': list(AcademicYear.objects.filter(college=college).order_by('-starts_on', '-id')),
        'program': list(Program.objects.filter(college=college).select_related('department')),
        'program_class': list(ProgramClass.objects.filter(college=college).select_related('program')),
        'semester': list(Semester.objects.filter(college=college).select_related('program_class__program__department').order_by('program_class__program__department__code', 'number')),
        'division': list(Division.objects.filter(college=college).select_related('program_class', 'academic_year')),
        'subject': list(Subject.objects.filter(college=college).select_related('semester', 'department')),
    }
    for key, (form_class, _, _) in FORM_CONFIG.items():
        if key == 'hod_assignment':
            continue
        for item in academics[key]:
            item.edit_form = form_class(instance=item, college=college)
    active_years = [y for y in academics['academic_year'] if y.is_active]
    archived_years = [y for y in academics['academic_year'] if not y.is_active]
    current_year = next((y for y in active_years if y.is_current), active_years[0] if active_years else None)
    previous_years = [y for y in academics['academic_year'] if y != current_year]

    staff_members = CollegeAccount.objects.filter(college=college).exclude(
        role=CollegeAccount.Role.STUDENT
    ).select_related('department').order_by('role', 'full_name')

    students = StudentProfile.objects.filter(account__college=college).select_related(
        'account', 'department', 'semester', 'program_class', 'division', 'academic_year'
    ).order_by('-id')[:200]

    # Deep Curriculum Explorer Context (Multi-Page Hierarchy)
    view_mode = request.GET.get('view')
    show_years_hub = (view_mode == 'years')
    curriculum_year_id = request.GET.get('year_id')
    curriculum_year = AcademicYear.objects.filter(college=college, id=curriculum_year_id).first() if curriculum_year_id else (current_year or (active_years[0] if active_years else None))
    if not curriculum_year and academics['academic_year']:
        curriculum_year = academics['academic_year'][0]

    curriculum_dept_id = request.GET.get('dept_id')
    curriculum_dept = Department.objects.filter(college=college, id=curriculum_dept_id).first() if curriculum_dept_id else None

    curriculum_classes = []
    curriculum_divisions = []
    curriculum_semesters = []
    curriculum_sem = None
    curriculum_students = []
    curriculum_subjects = []
    curriculum_offerings = []
    curriculum_div_id = None
    curriculum_division = None
    curriculum_division_name = None
    is_single_class = False
    single_class_student_count = 0
    active_semester = None
    closed_semesters = []
    all_faculty = list(CollegeAccount.objects.filter(college=college, role=CollegeAccount.Role.FACULTY, is_active=True).select_related('department').order_by('full_name'))

    # If no department is selected, calculate department directory statistics for Level 1
    if not curriculum_dept:
        for dept in departments:
            dept.sem_count = 2 if dept.code == 'FY' else 6
            dept.subject_count = Subject.objects.filter(college=college, department=dept).count()
            cur_ids = set(StudentProfile.objects.filter(account__college=college, department=dept).values_list('id', flat=True))
            hist_ids = set(StudentTermEnrollment.objects.filter(college=college, department=dept).values_list('student_profile_id', flat=True))
            dept.student_count = len(cur_ids | hist_ids)
            dept.faculty_count = CollegeAccount.objects.filter(college=college, department=dept, role=CollegeAccount.Role.FACULTY, is_active=True).count()
    else:
        # Level 2, 3 & 4: Department selected
        curriculum_classes = list(ProgramClass.objects.filter(college=college, program__department=curriculum_dept).order_by('sequence'))
        
        # Unique divisions for this department and academic year
        raw_divs = Division.objects.filter(
            college=college, program_class__program__department=curriculum_dept, academic_year=curriculum_year
        ).order_by('name', 'id')
        seen_d = set()
        curriculum_divisions = []
        for d in raw_divs:
            clean_code = re.sub(r'(?i)^division\s*', '', d.name.strip()).strip().upper()
            norm_name = f"Division {clean_code}" if clean_code else d.name.strip().upper()
            if norm_name not in seen_d:
                seen_d.add(norm_name)
                d.display_name = norm_name
                d.student_count = _division_student_count(college, curriculum_dept, curriculum_year, d)
                curriculum_divisions.append(d)
        
        single_class_student_count = _division_student_count(college, curriculum_dept, curriculum_year, None)

        curriculum_div_id = request.GET.get('division_id')
        curriculum_division = None
        is_single_class = False
        curriculum_division_name = None

        if curriculum_divisions:
            if curriculum_div_id and curriculum_div_id not in ('single', '0'):
                curriculum_division = next((d for d in curriculum_divisions if str(d.id) == str(curriculum_div_id)), None)
                if curriculum_division:
                    curriculum_div_id = str(curriculum_division.id)
                    curriculum_division_name = getattr(curriculum_division, 'display_name', None) or (
                        curriculum_division.name if curriculum_division.name.startswith("Division") else f"Division {curriculum_division.name}"
                    )
        else:
            if curriculum_div_id in ('single', '0') or curriculum_div_id:
                is_single_class = True
                curriculum_div_id = 'single'
                curriculum_division_name = "Class"

        if curriculum_dept.code == 'FY':
            curriculum_semesters = list(Semester.objects.filter(college=college, program_class__program__department=curriculum_dept, number__in=[1, 2]).order_by('number'))
        else:
            curriculum_semesters = list(Semester.objects.filter(college=college, program_class__program__department=curriculum_dept, number__in=[3, 4, 5, 6, 7, 8]).order_by('number'))
        if not curriculum_semesters:
            ensure_department_semesters(college, curriculum_dept)
            if curriculum_dept.code == 'FY':
                curriculum_semesters = list(Semester.objects.filter(college=college, program_class__program__department=curriculum_dept, number__in=[1, 2]).order_by('number'))
            else:
                curriculum_semesters = list(Semester.objects.filter(college=college, program_class__program__department=curriculum_dept, number__in=[3, 4, 5, 6, 7, 8]).order_by('number'))

        active_semester = next((s for s in curriculum_semesters if s.is_open), None)
        closed_semesters = [s for s in curriculum_semesters if not s.is_open]

        # Level 4: Specific semester selected
        curriculum_sem_id = request.GET.get('semester_id')
        if curriculum_sem_id:
            curriculum_sem = Semester.objects.filter(college=college, id=curriculum_sem_id, program_class__program__department=curriculum_dept).first()

        if curriculum_sem:
            curriculum_students, curriculum_subjects, curriculum_offerings = _load_semester_workspace_data(
                college, curriculum_dept, curriculum_year, curriculum_sem, curriculum_division, is_single_class
            )
            roll_forward_sources = list_roll_forward_sources(
                college, curriculum_sem, target_year=curriculum_year, target_division=curriculum_division
            )
            division_students = []
        else:
            roll_forward_sources = []
            division_students = (
                list_division_students(college, curriculum_dept, curriculum_year, curriculum_division)
                if (curriculum_division or is_single_class)
                else []
            )

    account = CollegeAccount.objects.filter(id=request.session.get(COLLEGE_SESSION_KEY), college=college).first()
    return render(request, 'shivaji_polytechnic_college/admin/academics.html', {
        'college': college,
        'account': account,
        'role': 'admin',
        'forms': forms, 'active_form': active_form,
        'selected': selected, 'departments': departments,
        'show_years_hub': show_years_hub,
        'hod_accounts': CollegeAccount.objects.filter(
            college=college, role=CollegeAccount.Role.HOD, is_active=True
        ).select_related('department'),
        'academic_years': academics['academic_year'],
        'active_years': active_years,
        'archived_years': archived_years,
        'current_year': current_year,
        'previous_years': previous_years,
        'staff_form': staff_form,
        'staff_members': staff_members,
        'students': students,
        'admin_import_preview': admin_import_preview,
        'admin_import_batch': admin_import_batch,
        'admin_import_errors': admin_import_errors,
        'programs': academics['program'],
        'classes': academics['program_class'],
        'semesters': academics['semester'],
        'divisions': academics['division'],
        'subjects': academics['subject'],
        'curriculum_year': curriculum_year,
        'curriculum_dept': curriculum_dept,
        'curriculum_div_id': curriculum_div_id,
        'curriculum_division': curriculum_division,
        'curriculum_division_name': curriculum_division_name,
        'is_single_class': is_single_class,
        'single_class_student_count': single_class_student_count,
        'active_semester': active_semester,
        'closed_semesters': closed_semesters,
        'curriculum_classes': curriculum_classes,
        'curriculum_divisions': curriculum_divisions,
        'curriculum_semesters': curriculum_semesters,
        'curriculum_sem': curriculum_sem,
        'curriculum_students': curriculum_students,
        'division_students': division_students if curriculum_dept else [],
        'curriculum_subjects': curriculum_subjects,
        'roll_forward_sources': roll_forward_sources if curriculum_dept else [],
        'curriculum_offerings': curriculum_offerings,
        'all_faculty': all_faculty,
    })


@role_required(CollegeAccount.Role.HOD)
def hod_academics(request):
    college = get_college()
    account = get_object_or_404(
        CollegeAccount, id=request.session[COLLEGE_SESSION_KEY],
        college=college, role=CollegeAccount.Role.HOD, is_active=True,
    )
    department = account.department
    if not department or department.hod_id != account.id:
        raise PermissionDenied

    view_mode = request.GET.get('view')
    show_years_hub = (view_mode == 'years')

    academic_years = list(AcademicYear.objects.filter(college=college).order_by('-starts_on', '-id'))
    active_years = [y for y in academic_years if y.is_active]
    current_year = next((y for y in active_years if y.is_current), active_years[0] if active_years else None)

    curriculum_year_id = request.GET.get('year_id')
    curriculum_year = AcademicYear.objects.filter(college=college, id=curriculum_year_id).first() if curriculum_year_id else (current_year or (active_years[0] if active_years else None))
    if not curriculum_year and academic_years:
        curriculum_year = academic_years[0]

    # Department is strictly locked to HOD's own department
    curriculum_dept = department

    # POST Operations for HOD
    if request.method == 'POST':
        action = request.POST.get('action')
        hod_guarded_actions = (
            'create_division_inline',
            'create_subject_inline',
            'assign_teacher_inline',
            'direct_upload_students',
            'division_upload_students',
            'roll_forward_students',
        )
        if curriculum_year and not curriculum_year.is_active and action in hod_guarded_actions:
            messages.error(request, f'Academic Year "{curriculum_year.name}" is closed (read-only). Changes are disabled.')
            ref = request.META.get('HTTP_REFERER')
            return redirect(ref if ref else 'college_001:hod_academics')

        if action == 'create_division_inline':
            div_name = request.POST.get('division_name', '').strip()
            ensure_department_semesters(college, curriculum_dept)
            class_id = request.POST.get('class_id')
            p_class = (
                get_object_or_404(ProgramClass, id=class_id, program__department=curriculum_dept, college=college)
                if class_id
                else ProgramClass.objects.filter(college=college, program__department=curriculum_dept).order_by('sequence', 'id').first()
            )
            formatted_name = normalize_division_name(div_name)
            if not p_class:
                messages.error(request, 'Please specify an academic class for the division.')
            elif not formatted_name:
                messages.error(request, 'Division name is required (e.g. A or B).')
            else:
                existing = Division.objects.filter(
                    college=college,
                    program_class__program__department=curriculum_dept,
                    academic_year=curriculum_year,
                    name__iexact=formatted_name,
                ).first()
                if existing:
                    messages.warning(request, f'"{formatted_name}" already exists for {curriculum_dept.name}.')
                else:
                    Division.objects.create(
                        college=college, program_class=p_class,
                        academic_year=curriculum_year, name=formatted_name, is_active=True,
                    )
                    messages.success(request, f'"{formatted_name}" created successfully for {p_class.name} with semesters ready.')
            ref = request.META.get('HTTP_REFERER')
            return redirect(ref if ref else 'college_001:hod_academics')

        elif action == 'create_subject_inline':
            code = request.POST.get('code', '').strip().upper()
            name = request.POST.get('name', '').strip()
            credits_val = int(request.POST.get('credits', '0') or 0)
            has_theory = 'has_theory' in request.POST
            has_practical = 'has_practical' in request.POST
            if not has_theory and not has_practical:
                has_theory = True
            sem_id = request.POST.get('semester_id')
            sem = get_object_or_404(Semester, id=sem_id, program_class__program__department=curriculum_dept, college=college) if sem_id else None
            if sem and code and name:
                subject, created = Subject.objects.get_or_create(
                    college=college, program_class=sem.program_class, semester=sem, code=code,
                    defaults={'name': name, 'credits': credits_val, 'department': curriculum_dept, 'has_theory': has_theory, 'has_practical': has_practical, 'is_active': True}
                )
                if not created:
                    subject.name = name
                    subject.credits = credits_val
                    subject.has_theory = has_theory
                    subject.has_practical = has_practical
                    subject.save(update_fields=['name', 'credits', 'has_theory', 'has_practical'])
                ensure_subject_offerings(college, subject, sem, curriculum_year)
                messages.success(request, f'Subject "{code} - {name}" created for {sem.name}.')
            else:
                messages.error(request, 'Please provide valid subject code, name, and semester.')
            ref = request.META.get('HTTP_REFERER')
            return redirect(ref if ref else 'college_001:hod_academics')

        elif action == 'assign_teacher_inline':
            sub_id = request.POST.get('subject_id')
            fac_id_th = request.POST.get('faculty_id_th') or request.POST.get('faculty_id')
            same_teacher = request.POST.get('same_teacher') == 'on'
            fac_id_pr = request.POST.get('faculty_id_pr')
            if same_teacher or not fac_id_pr:
                fac_id_pr = fac_id_th

            sem_id = request.POST.get('semester_id')
            sem = get_object_or_404(Semester, id=sem_id, program_class__program__department=curriculum_dept, college=college) if sem_id else None
            subject = get_object_or_404(Subject, id=sub_id, department=curriculum_dept, college=college) if sub_id else None
            teacher_th = get_object_or_404(CollegeAccount, id=fac_id_th, role=CollegeAccount.Role.FACULTY, is_active=True, college=college) if fac_id_th else None
            teacher_pr = get_object_or_404(CollegeAccount, id=fac_id_pr, role=CollegeAccount.Role.FACULTY, is_active=True, college=college) if fac_id_pr else teacher_th

            if subject and teacher_th and sem:
                with transaction.atomic(using=get_current_database_alias()):
                    ensure_subject_offerings(
                        college, subject, sem, curriculum_year,
                        faculty_owner_id_th=teacher_th.id,
                        faculty_owner_id_pr=teacher_pr.id if teacher_pr else teacher_th.id,
                        assigned_by=account,
                    )
                messages.success(request, f'Teachers assigned to "{subject.code} - {subject.name}".')
            else:
                messages.error(request, 'Please select both a valid subject and faculty teacher.')
            ref = request.META.get('HTTP_REFERER')
            return redirect(ref if ref else 'college_001:hod_academics')

        elif action == 'direct_upload_students':
            upload = request.FILES.get('student_file')
            sem_id = request.POST.get('semester_id')
            div_id = request.POST.get('division_id')
            sem = get_object_or_404(Semester, id=sem_id, program_class__program__department=curriculum_dept, college=college) if sem_id else None
            if not upload or upload.size > 5 * 1024 * 1024:
                messages.error(request, 'Upload an Excel workbook (.xlsx) no larger than 5 MB.')
            elif not sem:
                messages.error(request, 'Invalid semester term specified for upload.')
            else:
                target_div = None
                if div_id and div_id not in ('single', '0'):
                    target_div = Division.objects.filter(id=div_id, program_class__program__department=curriculum_dept, college=college).first()
                rows, errs = parse_student_workbook(
                    upload, college, curriculum_dept,
                    default_program_class_id=sem.program_class_id,
                    default_academic_year_id=curriculum_year.id if curriculum_year else None,
                    default_semester_id=sem.id,
                    default_division_id=target_div.id if target_div else None,
                )
                if errs:
                    for err in errs[:3]:
                        messages.error(request, err)
                elif rows:
                    temp_pw = request.POST.get('temporary_password', '').strip() or 'Pass@1470'
                    create_students(rows, college, curriculum_dept, temp_pw)
                    messages.success(request, f'Successfully imported {len(rows)} students into {curriculum_dept.name} ({sem.name}).')
            ref = request.META.get('HTTP_REFERER')
            return redirect(ref if ref else 'college_001:hod_academics')

        elif action == 'division_upload_students':
            div_id = request.POST.get('division_id')
            target_div = (
                Division.objects.filter(
                    id=div_id, program_class__program__department=curriculum_dept, college=college
                ).first()
                if div_id and div_id not in ('single', '0')
                else None
            )
            _handle_division_upload_post(request, college, curriculum_year, curriculum_dept, target_div)
            ref = request.META.get('HTTP_REFERER')
            return redirect(ref if ref else 'college_001:hod_academics')

        elif action == 'roll_forward_students':
            sem_id = request.POST.get('semester_id')
            div_id = request.POST.get('division_id')
            sem = get_object_or_404(Semester, id=sem_id, program_class__program__department=curriculum_dept, college=college) if sem_id else None
            target_div = (
                Division.objects.filter(
                    id=div_id, program_class__program__department=curriculum_dept, college=college
                ).first()
                if div_id and div_id not in ('single', '0')
                else None
            )
            _handle_roll_forward_post(
                request, college, curriculum_year, curriculum_dept, sem, target_div, allowed_dept=curriculum_dept
            )
            ref = request.META.get('HTTP_REFERER')
            return redirect(ref if ref else 'college_001:hod_academics')

    # Query Classes and Divisions for HOD's department
    curriculum_classes = list(ProgramClass.objects.filter(college=college, program__department=curriculum_dept).order_by('sequence'))
    raw_divs = Division.objects.filter(
        college=college, program_class__program__department=curriculum_dept, academic_year=curriculum_year
    ).order_by('name', 'id')
    seen_d = set()
    curriculum_divisions = []
    for d in raw_divs:
        clean_code = re.sub(r'(?i)^division\s*', '', d.name.strip()).strip().upper()
        norm_name = f"Division {clean_code}" if clean_code else d.name.strip().upper()
        if norm_name not in seen_d:
            seen_d.add(norm_name)
            d.display_name = norm_name
            d.student_count = _division_student_count(college, curriculum_dept, curriculum_year, d)
            curriculum_divisions.append(d)

    single_class_student_count = _division_student_count(college, curriculum_dept, curriculum_year, None)

    curriculum_div_id = request.GET.get('division_id')
    curriculum_division = None
    is_single_class = False

    if curriculum_divisions:
        # Cohort has divisions (Division A, Division B, etc.) -> NEVER select 'Class'
        if curriculum_div_id and curriculum_div_id not in ('single', '0'):
            curriculum_division = next((d for d in curriculum_divisions if str(d.id) == str(curriculum_div_id)), None)
        if not curriculum_division:
            # First division (e.g. Division A) is selected by default
            curriculum_division = curriculum_divisions[0]
        curriculum_div_id = str(curriculum_division.id)
        curriculum_division_name = getattr(curriculum_division, 'display_name', None) or (
            curriculum_division.name if curriculum_division.name.startswith("Division") else f"Division {curriculum_division.name}"
        )
        is_single_class = False
    else:
        # No divisions exist -> strictly single Class
        is_single_class = True
        curriculum_division = None
        curriculum_div_id = 'single'
        curriculum_division_name = "Class"

    # Semesters for HOD's department
    if curriculum_dept.code == 'FY':
        curriculum_semesters = list(Semester.objects.filter(college=college, program_class__program__department=curriculum_dept, number__in=[1, 2]).order_by('number'))
    else:
        curriculum_semesters = list(Semester.objects.filter(college=college, program_class__program__department=curriculum_dept, number__in=[3, 4, 5, 6, 7, 8]).order_by('number'))
    if not curriculum_semesters:
        ensure_department_semesters(college, curriculum_dept)
        if curriculum_dept.code == 'FY':
            curriculum_semesters = list(Semester.objects.filter(college=college, program_class__program__department=curriculum_dept, number__in=[1, 2]).order_by('number'))
        else:
            curriculum_semesters = list(Semester.objects.filter(college=college, program_class__program__department=curriculum_dept, number__in=[3, 4, 5, 6, 7, 8]).order_by('number'))

    active_semester = next((s for s in curriculum_semesters if s.is_open), None)
    closed_semesters = [s for s in curriculum_semesters if not s.is_open]

    curriculum_sem_id = request.GET.get('semester_id')
    curriculum_sem = None
    if curriculum_sem_id:
        curriculum_sem = Semester.objects.filter(college=college, id=curriculum_sem_id, program_class__program__department=curriculum_dept).first()

    curriculum_students = []
    curriculum_subjects = []
    curriculum_offerings = []
    roll_forward_sources = []
    division_students = []
    if curriculum_sem:
        curriculum_students, curriculum_subjects, curriculum_offerings = _load_semester_workspace_data(
            college, curriculum_dept, curriculum_year, curriculum_sem, curriculum_division, is_single_class
        )
        roll_forward_sources = list_roll_forward_sources(
            college,
            curriculum_sem,
            target_year=curriculum_year,
            target_division=curriculum_division,
            department=curriculum_dept,
        )
    elif curriculum_division or is_single_class:
        division_students = list_division_students(
            college, curriculum_dept, curriculum_year, curriculum_division
        )

    all_faculty = list(CollegeAccount.objects.filter(college=college, role=CollegeAccount.Role.FACULTY, is_active=True).select_related('department').order_by('full_name'))

    return render(request, 'shivaji_polytechnic_college/hod/academics.html', {
        'college': college,
        'account': account,
        'role': account.role,
        'show_years_hub': show_years_hub,
        'department': curriculum_dept,
        'academic_years': academic_years,
        'active_years': active_years,
        'current_year': current_year,
        'curriculum_year': curriculum_year,
        'curriculum_dept': curriculum_dept,
        'curriculum_classes': curriculum_classes,
        'curriculum_divisions': curriculum_divisions,
        'curriculum_div_id': curriculum_div_id,
        'curriculum_division': curriculum_division,
        'curriculum_division_name': curriculum_division_name,
        'is_single_class': is_single_class,
        'single_class_student_count': single_class_student_count,
        'curriculum_semesters': curriculum_semesters,
        'active_semester': active_semester,
        'closed_semesters': closed_semesters,
        'curriculum_sem': curriculum_sem,
        'curriculum_students': curriculum_students,
        'division_students': division_students if curriculum_dept else [],
        'curriculum_subjects': curriculum_subjects,
        'roll_forward_sources': roll_forward_sources if curriculum_dept else [],
        'curriculum_offerings': curriculum_offerings,
        'all_faculty': all_faculty,
    })


@role_required(CollegeAccount.Role.HOD)
@require_POST
def assign_faculty(request, offering_id):
    college = get_college()
    account = get_object_or_404(
        CollegeAccount, id=request.session[COLLEGE_SESSION_KEY],
        college=college, role=CollegeAccount.Role.HOD, is_active=True,
    )
    offering = get_object_or_404(
        CourseOffering, id=offering_id, college=college,
        department=account.department,
    )
    if offering.academic_year and not offering.academic_year.is_active:
        messages.error(request, f'Academic Year "{offering.academic_year.name}" is closed. Cannot allocate faculty in an archived year.')
        return redirect('college_001:hod_academics')
    faculty = get_object_or_404(
        CollegeAccount, id=request.POST.get('faculty_id'), college=college,
        department=account.department, role=CollegeAccount.Role.FACULTY,
        is_active=True,
    )
    FacultyCourseAssignment.objects.get_or_create(
        offering=offering, faculty=faculty, defaults={'assigned_by': account}
    )
    messages.success(request, f'{faculty.full_name} assigned.')
    return redirect('college_001:hod_academics')


@college_login_required
@require_POST
def toggle_academic_year_status(request, year_id):
    college = get_college()
    account = get_object_or_404(
        CollegeAccount, id=request.session[COLLEGE_SESSION_KEY], college=college, is_active=True
    )
    if account.role != CollegeAccount.Role.ADMIN:
        raise PermissionDenied('Only Administrators may open or close academic years.')

    year = get_object_or_404(AcademicYear, id=year_id, college=college)
    year.is_active = not year.is_active
    year.save(update_fields=['is_active'])

    extra = ''
    if not year.is_active and not AcademicYear.objects.filter(college=college, is_active=True).exists():
        _, closed_sems, _ = bulk_update_semester_status(college, mode='close_all')
        if closed_sems:
            extra = f' Also closed {closed_sems} active semester(s).'

    status_str = "OPEN (Active)" if year.is_active else "CLOSED (Archived)"
    messages.success(request, f'Academic Year "{year.name}" is now {status_str}.{extra}')
    referer = request.META.get('HTTP_REFERER')
    if referer:
        return redirect(referer)
    return redirect('college_001:admin_academics')


@role_required(CollegeAccount.Role.ADMIN)
def admin_active_semesters(request):
    """Dedicated College Admin control center to activate/close semesters by class or all branches."""
    college = get_college()
    account = request.college_account
    all_years = list(AcademicYear.objects.filter(college=college).order_by('-is_current', '-starts_on', '-id'))
    year_id = request.POST.get('year_id') or request.GET.get('year_id')
    selected_year = (
        next((y for y in all_years if str(y.id) == str(year_id)), None)
        if year_id
        else (next((y for y in all_years if y.is_current and y.is_active), None) or (all_years[0] if all_years else None))
    )

    departments = list(Department.objects.filter(college=college, is_active=True).order_by('code', 'name'))
    for dept in departments:
        ensure_department_semesters(college, dept)

    if request.method == 'POST':
        if selected_year and not selected_year.is_active:
            messages.error(request, f'Academic Batch "{selected_year.name}" is closed (read-only).')
            return redirect(f"{request.path}?year_id={selected_year.id}")

        mode = (request.POST.get('mode') or '').strip()
        sem_num = request.POST.get('semester_number')
        dept_filter = request.POST.get('department_id')
        opened, closed, attached = bulk_update_semester_status(
            college,
            mode=mode,
            semester_number=int(sem_num) if sem_num and sem_num.isdigit() else None,
            department_id=int(dept_filter) if dept_filter and dept_filter.isdigit() else None,
        )
        if mode == 'close_all':
            messages.success(request, f'Closed {closed} active semester(s). All records remain preserved in read-only history.')
        elif mode == 'set_single_global':
            extra = f' Attached {attached} waiting student(s).' if attached else ''
            scope = 'First Year (FY)' if str(sem_num) in ('1', '2') else 'all branch departments'
            messages.success(request, f'Semester {sem_num} is now the ONLY active semester ({scope}). All other semesters closed.{extra}')
        elif mode == 'close_fy':
            messages.success(request, f'Closed {closed} First Year (FY) semester(s).')
        elif mode == 'set_fy':
            extra = f' Attached {attached} waiting FY student(s).' if attached else ''
            messages.success(request, f'First Year (FY) Semester {sem_num} is now ACTIVE.{extra}')
        elif mode == 'set_branches':
            extra = f' Attached {attached} waiting branch student(s).' if attached else ''
            messages.success(request, f'Semester {sem_num} is now ACTIVE across all branch departments.{extra}')
        else:
            extra = f' Attached {attached} waiting division student(s).' if attached else ''
            messages.success(request, f'Activated {opened} semester(s), closed {closed} previous term(s).{extra}')
        redir = f"{request.path}?year_id={selected_year.id}" if selected_year else request.path
        return redirect(redir)

    all_semesters = list(
        Semester.objects.filter(college=college, program_class__program__department__in=departments)
        .select_related('program_class__program__department')
        .order_by('number')
    )
    sems_by_dept = {}
    open_nums_global = set()
    active_count = 0
    closed_count = 0
    for s in all_semesters:
        dept_obj = s.program_class.program.department
        sems_by_dept.setdefault(dept_obj.id, {})[s.number] = s
        if s.is_open:
            active_count += 1
            open_nums_global.add(s.number)
        else:
            closed_count += 1

    dept_summary = []
    for dept in departments:
        d_map = sems_by_dept.get(dept.id, {})
        open_nums = sorted(num for num, sem_obj in d_map.items() if sem_obj.is_open)
        dept_summary.append({
            'department': dept,
            'open_nums': open_nums,
            'is_fy': (dept.code or '').upper() == 'FY',
        })

    waiting_students_count = StudentProfile.objects.filter(
        account__college=college,
        account__is_active=True,
        semester__isnull=True,
    ).count()

    return render(request, 'shivaji_polytechnic_college/admin/active_semesters.html', {
        'college': college,
        'account': account,
        'role': account.role,
        'all_years': all_years,
        'selected_year': selected_year,
        'open_nums_global': sorted(open_nums_global),
        'semester_buttons': [1, 2, 3, 4, 5, 6, 7, 8],
        'dept_summary': dept_summary,
        'active_count': active_count,
        'closed_count': closed_count,
        'waiting_students_count': waiting_students_count,
    })


@college_login_required
@require_POST
def toggle_semester_status(request, semester_id):
    college = get_college()
    account = get_object_or_404(
        CollegeAccount, id=request.session[COLLEGE_SESSION_KEY], college=college, is_active=True
    )
    if account.role != CollegeAccount.Role.ADMIN:
        raise PermissionDenied('Only College Administrators may open or close semesters.')

    semester = get_object_or_404(Semester, id=semester_id, college=college)
    dept = semester.program_class.program.department

    with transaction.atomic(using=get_current_database_alias()):
        if not semester.is_open:
            # Close sibling semesters in the SAME class only (so FY/SY/TY/LY can run concurrently).
            Semester.objects.filter(
                college=college,
                program_class=semester.program_class,
            ).update(is_open=False, closed_at=timezone.now())
            semester.is_open = True
            semester.closed_at = None
            semester.save(update_fields=['is_open', 'closed_at'])
            attached = attach_unassigned_division_students_to_semester(college, dept, semester)
            extra = f' Attached {attached} waiting division student(s).' if attached else ''
            messages.success(request, f'{semester.name} ({dept.code}) is now OPEN (ACTIVE).{extra}')
        else:
            semester.is_open = False
            semester.closed_at = timezone.now()
            semester.save(update_fields=['is_open', 'closed_at'])
            messages.success(request, f'{semester.name} ({dept.code}) has been CLOSED.')

    referer = request.META.get('HTTP_REFERER')
    if referer:
        return redirect(referer)
    return redirect('college_001:admin_active_semesters')


@college_login_required
@require_POST
def delete_student(request, student_id):
    college = get_college()
    account = get_object_or_404(
        CollegeAccount, id=request.session[COLLEGE_SESSION_KEY], college=college, is_active=True
    )
    if account.role != CollegeAccount.Role.ADMIN:
        raise PermissionDenied('Only College Administrators hold authority to delete student records.')

    profile = get_object_or_404(
        StudentProfile.objects.select_related('account', 'department', 'semester', 'academic_year'),
        id=student_id, account__college=college
    )

    year_id = request.POST.get('academic_year_id')
    semester_id = request.POST.get('semester_id')
    target_year = AcademicYear.objects.filter(id=year_id, college=college).first() if year_id and year_id.isdigit() else profile.academic_year
    target_sem = Semester.objects.filter(id=semester_id, college=college).first() if semester_id and semester_id.isdigit() else profile.semester

    if (target_year and not target_year.is_active) or (target_sem and not target_sem.is_open):
        messages.error(request, 'This term or academic year is closed (read-only). Past student records cannot be deleted.')
        referer = request.META.get('HTTP_REFERER')
        return redirect(referer if referer else 'college_001:admin_academics')

    student_name = profile.account.full_name
    # If the student already moved on to another semester/department, only remove them from this term
    if target_sem and profile.semester_id != target_sem.id:
        with transaction.atomic(using=get_current_database_alias()):
            StudentTermEnrollment.objects.filter(
                student_profile=profile, semester=target_sem,
                **({'academic_year': target_year} if target_year else {}),
            ).delete()
            CourseEnrollment.objects.filter(
                student_profile=profile, offering__semester=target_sem,
                **({'offering__academic_year': target_year} if target_year else {}),
            ).delete()
        messages.success(request, f'Removed "{student_name}" from {target_sem.name} (active record in {profile.semester.name if profile.semester else "current class"} preserved).')
    else:
        student_account = profile.account
        with transaction.atomic(using=get_current_database_alias()):
            profile.delete()
            student_account.delete()
        messages.success(request, f'Student record for "{student_name}" was successfully deleted.')

    referer = request.META.get('HTTP_REFERER')
    if referer:
        return redirect(referer)
    return redirect('college_001:admin_academics')


@college_login_required
@require_POST
def bulk_delete_students(request):
    college = get_college()
    account = get_object_or_404(
        CollegeAccount, id=request.session[COLLEGE_SESSION_KEY], college=college, is_active=True
    )
    if account.role != CollegeAccount.Role.ADMIN:
        raise PermissionDenied('Only College Administrators hold authority to delete student records.')

    year_id = request.POST.get('academic_year_id')
    semester_id = request.POST.get('semester_id')
    division_id = request.POST.get('division_id')
    department_id = request.POST.get('department_id')

    target_year = AcademicYear.objects.filter(id=year_id, college=college).first() if year_id and year_id.isdigit() else None
    target_sem = Semester.objects.filter(id=semester_id, college=college).first() if semester_id and semester_id.isdigit() else None
    if (target_year and not target_year.is_active) or (target_sem and not target_sem.is_open):
        messages.error(request, 'This term or academic year is closed (read-only). Past student records cannot be deleted.')
        referer = request.META.get('HTTP_REFERER')
        return redirect(referer if referer else 'college_001:admin_academics')

    queryset = StudentProfile.objects.filter(account__college=college)
    if department_id and department_id.isdigit():
        queryset = queryset.filter(department_id=int(department_id))
    if semester_id and semester_id.isdigit():
        queryset = queryset.filter(semester_id=int(semester_id))
    if division_id and division_id.isdigit():
        queryset = queryset.filter(division_id=int(division_id))
    elif division_id == 'single':
        queryset = queryset.filter(division__isnull=True)

    count = queryset.count()
    if count == 0:
        messages.warning(request, 'No matching active student records found to delete.')
    else:
        with transaction.atomic(using=get_current_database_alias()):
            account_ids = list(queryset.values_list('account_id', flat=True))
            queryset.delete()
            CollegeAccount.objects.filter(id__in=account_ids, college=college).delete()
        messages.success(request, f'Successfully deleted {count} student records from the selected active roster.')

    referer = request.META.get('HTTP_REFERER')
    if referer:
        return redirect(referer)
    return redirect('college_001:admin_academics')


@require_POST
@role_required(CollegeAccount.Role.ADMIN)
def delete_division(request, division_id):
    college = get_college()
    division = get_object_or_404(Division, id=division_id, college=college)
    
    if division.academic_year and not division.academic_year.is_active:
        messages.error(request, f'Academic Year "{division.academic_year.name}" is closed (read-only). Deleting divisions is disabled.')
        ref = request.META.get('HTTP_REFERER')
        return redirect(ref if ref else 'college_001:admin_academics')

    div_name = division.name
    StudentProfile.objects.filter(division=division).update(division=None)
    division.delete()
    messages.success(request, f'Division "{div_name}" has been deleted successfully.')

    referer = request.META.get('HTTP_REFERER')
    if referer:
        return redirect(referer)
    return redirect('college_001:admin_academics')


@require_POST
@role_required(CollegeAccount.Role.ADMIN, CollegeAccount.Role.HOD)
def delete_subject(request, subject_id):
    college = get_college()
    subject = get_object_or_404(Subject, id=subject_id, college=college)
    account = get_object_or_404(CollegeAccount, id=request.session[COLLEGE_SESSION_KEY], college=college, is_active=True)

    if account.role == CollegeAccount.Role.HOD and subject.department_id != account.department_id:
        raise PermissionDenied('You can only delete subjects belonging to your own department.')
    if account.role not in (CollegeAccount.Role.ADMIN, CollegeAccount.Role.HOD):
        raise PermissionDenied('Only Administrators or HODs may delete subjects.')

    default_redirect = 'college_001:hod_academics' if account.role == CollegeAccount.Role.HOD else 'college_001:admin_academics'

    # Check if academic year is closed
    year_id = request.POST.get('academic_year_id')
    if year_id:
        target_year = AcademicYear.objects.filter(id=year_id, college=college).first()
        if target_year and not target_year.is_active:
            messages.error(request, f'Academic Year "{target_year.name}" is closed (read-only). Deleting subjects is disabled.')
            ref = request.META.get('HTTP_REFERER')
            return redirect(ref if ref else default_redirect)

    # Check if semester is closed
    if subject.semester and not subject.semester.is_open:
        messages.error(request, f'Semester "{subject.semester.name}" is closed (read-only). Deleting subjects is disabled.')
        ref = request.META.get('HTTP_REFERER')
        return redirect(ref if ref else default_redirect)

    sub_title = f"{subject.code} - {subject.name}"
    with transaction.atomic(using=get_current_database_alias()):
        offerings = CourseOffering.objects.filter(subject=subject, college=college)
        for off in offerings:
            try:
                from ..models import (
                    Assignment, AttendanceRecord, AttendanceSession, AttendancePolicyAudit,
                    AttendancePolicy, GradeCalculationAudit, GradePolicyAudit, GradebookPolicy,
                    LiveClassVisit, LiveClassAudit, LiveClassNotification, LiveClass,
                    QuestionBankQuestion
                )
                Assignment.objects.filter(offering=off).delete()
                AttendanceRecord.objects.filter(session__offering=off).delete()
                AttendanceSession.objects.filter(offering=off).delete()
                AttendancePolicyAudit.objects.filter(policy__offering=off).delete()
                AttendancePolicy.objects.filter(offering=off).delete()
                GradeCalculationAudit.objects.filter(offering=off).delete()
                GradePolicyAudit.objects.filter(policy__offering=off).delete()
                GradebookPolicy.objects.filter(offering=off).delete()
                LiveClassVisit.objects.filter(live_class__offering=off).delete()
                LiveClassAudit.objects.filter(live_class__offering=off).delete()
                LiveClassNotification.objects.filter(live_class__offering=off).delete()
                LiveClass.objects.filter(offering=off).delete()
                QuestionBankQuestion.objects.filter(subject=subject, college=college).delete()
            except Exception:
                pass
            CourseEnrollment.objects.filter(offering=off).delete()
            FacultyCourseAssignment.objects.filter(offering=off).delete()
        offerings.delete()
        subject.delete()

    messages.success(request, f'Subject "{sub_title}" was successfully deleted.')
    referer = request.META.get('HTTP_REFERER')
    if referer:
        return redirect(referer)
    return redirect(default_redirect)


@role_required(CollegeAccount.Role.ADMIN, CollegeAccount.Role.HOD, CollegeAccount.Role.FACULTY)
def download_student_import_template(request):
    import io
    from django.http import HttpResponse
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = 'Students'
    ws.append(['Roll Number', 'Full Name', 'Phone Number', 'Password'])
    ws.append(['2025CS001', 'Aarav Kulkarni', '9820010001', 'Pass@1234'])
    ws.append(['2025CS002', 'Ananya Sharma', '9820010002', 'Pass@5678'])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    response = HttpResponse(
        buf.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = 'attachment; filename="student_import_format.xlsx"'
    return response



