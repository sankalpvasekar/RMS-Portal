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
    Semester, StudentProfile, Subject,
    StudentImportPreview,
)
from ..permissions import COLLEGE_SESSION_KEY, role_required, college_login_required
from ..services.academic import create_students, parse_student_workbook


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
        if target_year and not target_year.is_active and action in ('create_division_inline', 'create_subject_inline', 'assign_teacher_inline', 'direct_upload_students'):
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
            pclass_id = request.POST.get('program_class_id')
            if pclass_id:
                pclass = ProgramClass.objects.filter(id=pclass_id, college=college).first()
            else:
                pclass = ProgramClass.objects.filter(college=college, program__department=dept).order_by('sequence', 'id').first() if dept else None
            
            # Format nicely: if user entered "A", format as "Division A"
            if div_name and not div_name.lower().startswith("division"):
                formatted_name = f"Division {div_name.upper()}"
            else:
                formatted_name = div_name

            if formatted_name and target_year and pclass:
                # Check for existing division with the same name for this department and academic year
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
                    messages.success(request, f'"{formatted_name}" created for {dept.code if dept else pclass.name} ({target_year.name}).')
            return redirect(f"{request.path}?year_id={target_year.id}&dept_id={dept_id or ''}")

        elif action == 'create_subject_inline':
            code = request.POST.get('code', '').strip().upper()
            name = request.POST.get('name', '').strip()
            credits_val = int(request.POST.get('credits', '0') or 0)
            sem = get_object_or_404(Semester, id=semester_id, college=college)
            dept = get_object_or_404(Department, id=dept_id, college=college)
            if code and name:
                Subject.objects.get_or_create(
                    college=college, program_class=sem.program_class, semester=sem, code=code,
                    defaults={'name': name, 'credits': credits_val, 'department': dept, 'is_active': True}
                )
                messages.success(request, f'Subject "{code} - {name}" created for {sem.name}.')
            redir = f"{request.path}?year_id={target_year.id if target_year else ''}&dept_id={dept.id}"
            if div_id:
                redir += f"&division_id={div_id}"
            redir += f"&semester_id={sem.id}"
            return redirect(redir)

        elif action == 'assign_teacher_inline':
            sub_id = request.POST.get('subject_id')
            fac_id = request.POST.get('faculty_id')
            subject = get_object_or_404(Subject, id=sub_id, college=college)
            teacher = get_object_or_404(CollegeAccount, id=fac_id, college=college, role=CollegeAccount.Role.FACULTY)
            sem = subject.semester
            dept = subject.department
            current_admin = CollegeAccount.objects.get(id=request.session[COLLEGE_SESSION_KEY])
            
            with transaction.atomic(using=get_current_database_alias()):
                CourseOffering.objects.filter(college=college, status='draft').update(status='published')
                offering, _ = CourseOffering.objects.get_or_create(
                    college=college,
                    code=f"{subject.code}-{target_year.name if target_year else 'GEN'}",
                    defaults={
                        'title': subject.name,
                        'subject': subject,
                        'department': dept,
                        'program_class': subject.program_class,
                        'semester': sem,
                        'academic_year': target_year,
                        'faculty_owner_id': teacher.id,
                        'status': CourseOffering.Status.PUBLISHED,
                        'is_active': True,
                    }
                )
                offering.faculty_owner_id = teacher.id
                offering.status = CourseOffering.Status.PUBLISHED
                offering.save(update_fields=['faculty_owner_id', 'status'])
                FacultyCourseAssignment.objects.get_or_create(
                    offering=offering, faculty=teacher, defaults={'assigned_by': current_admin}
                )
            messages.success(request, f'Teacher {teacher.full_name} assigned to "{subject.code} - {subject.name}".')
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
            dept.student_count = StudentProfile.objects.filter(account__college=college, department=dept).count()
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
                d.student_count = StudentProfile.objects.filter(
                    account__college=college, department=curriculum_dept, academic_year=curriculum_year, division=d
                ).count()
                curriculum_divisions.append(d)
        
        single_class_student_count = StudentProfile.objects.filter(
            account__college=college, department=curriculum_dept, academic_year=curriculum_year, division__isnull=True
        ).count()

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

        active_semester = next((s for s in curriculum_semesters if s.is_open), None)
        closed_semesters = [s for s in curriculum_semesters if not s.is_open]

        # Level 4: Specific semester selected
        curriculum_sem_id = request.GET.get('semester_id')
        if curriculum_sem_id:
            curriculum_sem = Semester.objects.filter(college=college, id=curriculum_sem_id, program_class__program__department=curriculum_dept).first()

        if curriculum_sem:
            student_filter = {
                'account__college': college,
                'department': curriculum_dept,
                'semester': curriculum_sem,
            }
            if curriculum_division:
                student_filter['division'] = curriculum_division
            elif is_single_class:
                student_filter['division__isnull'] = True
            curriculum_students = list(StudentProfile.objects.filter(**student_filter).select_related('account', 'division').order_by('-id'))
            curriculum_subjects = list(Subject.objects.filter(college=college, department=curriculum_dept, semester=curriculum_sem).order_by('code'))
            curriculum_offerings = list(CourseOffering.objects.filter(college=college, department=curriculum_dept, semester=curriculum_sem, academic_year=curriculum_year).prefetch_related('faculty_assignments__faculty'))
            
            offerings_by_subject = {off.subject_id: off for off in curriculum_offerings if off.subject_id}
            for subj in curriculum_subjects:
                subj.offering = offerings_by_subject.get(subj.id)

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
        'curriculum_subjects': curriculum_subjects,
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

        if action == 'create_division_inline':
            div_name = request.POST.get('division_name', '').strip()
            class_id = request.POST.get('class_id')
            p_class = get_object_or_404(ProgramClass, id=class_id, program__department=curriculum_dept, college=college) if class_id else None
            if not p_class:
                messages.error(request, 'Please specify an academic class for the division.')
            elif not div_name:
                messages.error(request, 'Division name is required (e.g. A or B).')
            else:
                existing = Division.objects.filter(
                    college=college, program_class=p_class,
                    academic_year=curriculum_year, name__iexact=div_name
                ).first()
                if existing:
                    messages.warning(request, f'Division "{div_name}" already exists for {p_class.name}.')
                else:
                    new_div = Division.objects.create(
                        college=college, program_class=p_class,
                        academic_year=curriculum_year, name=div_name
                    )
                    messages.success(request, f'Division "{div_name}" created successfully for {p_class.name}.')
            ref = request.META.get('HTTP_REFERER')
            return redirect(ref if ref else 'college_001:hod_academics')

        elif action == 'create_subject_inline':
            code = request.POST.get('code', '').strip().upper()
            name = request.POST.get('name', '').strip()
            credits_val = int(request.POST.get('credits', '0') or 0)
            sem_id = request.POST.get('semester_id')
            sem = get_object_or_404(Semester, id=sem_id, program_class__program__department=curriculum_dept, college=college) if sem_id else None
            if sem and code and name:
                Subject.objects.get_or_create(
                    college=college, program_class=sem.program_class, semester=sem, code=code,
                    defaults={'name': name, 'credits': credits_val, 'department': curriculum_dept, 'is_active': True}
                )
                messages.success(request, f'Subject "{code} - {name}" created for {sem.name}.')
            else:
                messages.error(request, 'Please provide valid subject code, name, and semester.')
            ref = request.META.get('HTTP_REFERER')
            return redirect(ref if ref else 'college_001:hod_academics')

        elif action == 'assign_teacher_inline':
            sub_id = request.POST.get('subject_id')
            fac_id = request.POST.get('faculty_id')
            sem_id = request.POST.get('semester_id')
            sem = get_object_or_404(Semester, id=sem_id, program_class__program__department=curriculum_dept, college=college) if sem_id else None
            subject = get_object_or_404(Subject, id=sub_id, department=curriculum_dept, college=college) if sub_id else None
            faculty = get_object_or_404(CollegeAccount, id=fac_id, role=CollegeAccount.Role.FACULTY, is_active=True, college=college) if fac_id else None

            if subject and faculty and sem:
                with transaction.atomic(using=get_current_database_alias()):
                    CourseOffering.objects.filter(college=college, status='draft').update(status='published')
                    offering, _ = CourseOffering.objects.get_or_create(
                        subject=subject, academic_year=curriculum_year, semester=sem,
                        college=college, department=curriculum_dept,
                        defaults={
                            'title': subject.name,
                            'code': subject.code,
                            'program_class': sem.program_class,
                            'faculty_owner_id': faculty.id,
                            'status': CourseOffering.Status.PUBLISHED,
                            'is_active': True,
                        }
                    )
                    offering.faculty_owner_id = faculty.id
                    offering.status = CourseOffering.Status.PUBLISHED
                    offering.save(update_fields=['faculty_owner_id', 'status'])
                    FacultyCourseAssignment.objects.filter(offering=offering).delete()
                    FacultyCourseAssignment.objects.create(
                        offering=offering, faculty=faculty, assigned_by=account
                    )
                    # Sync enrolled students
                    st_profiles = StudentProfile.objects.filter(
                        department=curriculum_dept, semester=sem, account__college=college
                    )
                    for sp in st_profiles:
                        CourseEnrollment.objects.get_or_create(
                            offering=offering, student_profile=sp,
                            defaults={'student_id': sp.account_id, 'is_active': True}
                        )
                messages.success(request, f'Teacher {faculty.full_name} assigned to {subject.code} - {subject.name}.')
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
            d.student_count = StudentProfile.objects.filter(
                account__college=college, department=curriculum_dept, academic_year=curriculum_year, division=d
            ).count()
            curriculum_divisions.append(d)

    single_class_student_count = StudentProfile.objects.filter(
        account__college=college, department=curriculum_dept, academic_year=curriculum_year, division__isnull=True
    ).count()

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

    active_semester = next((s for s in curriculum_semesters if s.is_open), None)
    closed_semesters = [s for s in curriculum_semesters if not s.is_open]

    curriculum_sem_id = request.GET.get('semester_id')
    curriculum_sem = None
    if curriculum_sem_id:
        curriculum_sem = Semester.objects.filter(college=college, id=curriculum_sem_id, program_class__program__department=curriculum_dept).first()

    curriculum_students = []
    curriculum_subjects = []
    curriculum_offerings = []
    if curriculum_sem:
        student_filter = {
            'account__college': college,
            'department': curriculum_dept,
            'semester': curriculum_sem,
        }
        if curriculum_division:
            student_filter['division'] = curriculum_division
        elif is_single_class:
            student_filter['division__isnull'] = True
        curriculum_students = list(StudentProfile.objects.filter(**student_filter).select_related('account', 'division').order_by('-id'))
        curriculum_subjects = list(Subject.objects.filter(college=college, department=curriculum_dept, semester=curriculum_sem).order_by('code'))
        curriculum_offerings = list(CourseOffering.objects.filter(college=college, department=curriculum_dept, semester=curriculum_sem, academic_year=curriculum_year).prefetch_related('faculty_assignments__faculty'))
        offerings_by_subject = {off.subject_id: off for off in curriculum_offerings if off.subject_id}
        for subj in curriculum_subjects:
            subj.offering = offerings_by_subject.get(subj.id)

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
        'curriculum_subjects': curriculum_subjects,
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

    status_str = "OPEN (Active)" if year.is_active else "CLOSED (Archived)"
    messages.success(request, f'Academic Year "{year.name}" is now {status_str}.')
    referer = request.META.get('HTTP_REFERER')
    if referer:
        return redirect(referer)
    return redirect('college_001:admin_academics')


@college_login_required
@require_POST
def toggle_semester_status(request, semester_id):
    college = get_college()
    account = get_object_or_404(
        CollegeAccount, id=request.session[COLLEGE_SESSION_KEY], college=college, is_active=True
    )
    if account.role not in (CollegeAccount.Role.ADMIN, CollegeAccount.Role.HOD):
        raise PermissionDenied('Only Administrators or HODs may open or close semesters.')

    semester = get_object_or_404(Semester, id=semester_id, college=college)
    dept = semester.program_class.program.department

    if account.role == CollegeAccount.Role.HOD and account.department_id != dept.id:
        raise PermissionDenied('You can only manage semesters within your own department.')

    with transaction.atomic(using=get_current_database_alias()):
        if not semester.is_open:
            # Strictly ONE semester can be active in this department at a time. Close all others.
            Semester.objects.filter(
                college=college,
                program_class__program__department=dept,
            ).update(is_open=False, closed_at=timezone.now())
            semester.is_open = True
            semester.closed_at = None
            semester.save(update_fields=['is_open', 'closed_at'])
            messages.success(request, f'{semester.name} ({dept.code}) is now OPEN (ACTIVE). All other semesters in {dept.code} are closed.')
        else:
            # Closing the semester leaves it closed (all semesters can be closed at the same time).
            semester.is_open = False
            semester.closed_at = timezone.now()
            semester.save(update_fields=['is_open', 'closed_at'])
            messages.success(request, f'{semester.name} ({dept.code}) has been CLOSED.')

    referer = request.META.get('HTTP_REFERER')
    if referer:
        return redirect(referer)
    if account.role == CollegeAccount.Role.HOD:
        return redirect('college_001:hod_academics')
    return redirect('college_001:admin_academics')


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
        StudentProfile.objects.select_related('account', 'department'),
        id=student_id, account__college=college
    )

    if account.role == CollegeAccount.Role.HOD and profile.department_id != account.department_id:
        raise PermissionDenied('You can only delete students belonging to your own department.')

    student_name = profile.account.full_name
    student_account = profile.account

    with transaction.atomic(using=get_current_database_alias()):
        profile.delete()
        student_account.delete()

    messages.success(request, f'Student record for "{student_name}" was successfully deleted.')
    referer = request.META.get('HTTP_REFERER')
    if referer:
        return redirect(referer)
    if account.role == CollegeAccount.Role.HOD:
        return redirect('college_001:hod_academics')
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

    semester_id = request.POST.get('semester_id')
    division_id = request.POST.get('division_id')
    department_id = account.department_id if account.role == CollegeAccount.Role.HOD else request.POST.get('department_id')

    queryset = StudentProfile.objects.filter(account__college=college)
    if department_id:
        queryset = queryset.filter(department_id=department_id)
    if semester_id:
        queryset = queryset.filter(semester_id=semester_id)
    if division_id:
        queryset = queryset.filter(division_id=division_id)

    count = queryset.count()
    if count == 0:
        messages.warning(request, 'No matching student records found to delete.')
    else:
        with transaction.atomic(using=get_current_database_alias()):
            account_ids = list(queryset.values_list('account_id', flat=True))
            queryset.delete()
            CollegeAccount.objects.filter(id__in=account_ids, college=college).delete()
        messages.success(request, f'Successfully deleted {count} student records from the selected roster.')

    referer = request.META.get('HTTP_REFERER')
    if referer:
        return redirect(referer)
    if account.role == CollegeAccount.Role.HOD:
        return redirect('college_001:hod_academics')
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



