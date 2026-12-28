import re
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db.models import Q
from config.tenant_context import get_current_database_alias, tenant_atomic
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from zipfile import BadZipFile

from ..models import (
    AcademicYear, CollegeAccount, CourseEnrollment, CourseOffering, Division,
    FacultyCourseAssignment, Program, ProgramClass, Semester, StudentProfile,
    StudentTermEnrollment, Subject,
)

ALIAS_MAP = {
    'name': 'full_name',
    'student_name': 'full_name',
    'student': 'full_name',
    'full_name': 'full_name',

    'phone': 'phone',
    'phone_number': 'phone',
    'mobile': 'phone',
    'mobile_number': 'phone',
    'contact': 'phone',
    'contact_number': 'phone',

    'password': 'password',
    'student_password': 'password',
    'user_password': 'password',
    'temp_password': 'password',
    'temporary_password': 'password',
    'pass': 'password',
    'pwd': 'password',

    'enrollment_number': 'enrollment_number',
    'enrollment': 'enrollment_number',
    'enrollment_no': 'enrollment_number',
    'roll_number': 'enrollment_number',
    'roll_no': 'enrollment_number',
    'prn': 'enrollment_number',

    'email': 'email',
    'email_id': 'email',

    'program_class': 'program_class',
    'class': 'program_class',

    'semester': 'semester',
    'sem': 'semester',

    'academic_year': 'academic_year',
    'batch': 'academic_year',
    'year': 'academic_year',

    'division': 'division',
    'div': 'division',
    'sec': 'division',
    'section': 'division',
}


def clean_phone_number(raw):
    if not raw:
        return ''
    cleaned = re.sub(r'\D', '', str(raw).strip())
    # If standard 10 or 12 digit with leading 91, keep last 10 digits if desired or clean string
    if len(cleaned) == 12 and cleaned.startswith('91'):
        cleaned = cleaned[2:]
    return cleaned


def parse_student_workbook(
    uploaded_file, college, department,
    default_program_class_id=None,
    default_academic_year_id=None,
    default_semester_id=None,
    default_division_id=None,
):
    try:
        workbook = load_workbook(uploaded_file, read_only=True, data_only=True)
        sheet = workbook.active
        raw_header = next(sheet.iter_rows(values_only=True))
    except (InvalidFileException, BadZipFile, OSError, StopIteration, KeyError) as error:
        raise ValidationError('The uploaded file is not a readable Excel workbook.') from error

    # Normalize header names and map to canonical names
    header = []
    for val in raw_header:
        clean_name = str(val or '').strip().lower().replace(' ', '_').replace('-', '_')
        canonical = ALIAS_MAP.get(clean_name, clean_name)
        header.append(canonical)

    indexes = {}
    for idx, col in enumerate(header):
        if col not in indexes:
            indexes[col] = idx

    default_class = None
    if default_program_class_id:
        default_class = ProgramClass.objects.filter(
            id=default_program_class_id, college=college, program__department=department
        ).first()

    default_year = None
    if default_academic_year_id:
        default_year = AcademicYear.objects.filter(id=default_academic_year_id, college=college).first()
    if not default_year:
        default_year = AcademicYear.objects.filter(college=college, is_current=True).first() or \
                       AcademicYear.objects.filter(college=college, is_active=True).first()

    default_sem = None
    if default_semester_id:
        default_sem = Semester.objects.filter(id=default_semester_id, college=college).first()

    default_div = None
    if default_division_id:
        default_div = Division.objects.filter(id=default_division_id, college=college).first()

    rows = []
    seen_phones = set()
    seen_enrollments = set()
    errors = []

    for row_number, values in enumerate(sheet.iter_rows(min_row=2, values_only=True), start=2):
        if not any(v is not None and str(v).strip() for v in values):
            continue

        data = {key: values[idx] if idx < len(values) else None for key, idx in indexes.items()}

        full_name = str(data.get('full_name') or '').strip()
        raw_phone = str(data.get('phone') or '').strip()
        phone = clean_phone_number(raw_phone)
        raw_enrollment = str(data.get('enrollment_number') or '').strip()
        email = str(data.get('email') or '').strip()
        password = str(data.get('password') or '').strip()

        # If enrollment number not provided, use phone number
        enrollment = raw_enrollment or phone

        if not phone and not enrollment:
            errors.append(f'Row {row_number}: Roll number or phone number is required.')
            continue

        if not full_name:
            full_name = enrollment or phone

        if phone:
            if phone in seen_phones:
                errors.append(f'Row {row_number}: Duplicate phone number ({phone}) in workbook.')
                continue
            seen_phones.add(phone)

        if enrollment:
            if enrollment in seen_enrollments:
                errors.append(f'Row {row_number}: Duplicate enrollment number ({enrollment}) in workbook.')
                continue
            seen_enrollments.add(enrollment)

        # Resolve Program Class
        row_class_str = str(data.get('program_class') or '').strip()
        prog_class = None
        if row_class_str:
            prog_class = ProgramClass.objects.filter(
                college=college, program__department=department, name__iexact=row_class_str
            ).first()
        if not prog_class:
            prog_class = default_class
        if not prog_class:
            # Fallback to first class in department
            prog_class = ProgramClass.objects.filter(
                college=college, program__department=department
            ).order_by('sequence').first()

        # Resolve Academic Year
        row_year_str = str(data.get('academic_year') or '').strip()
        acad_year = None
        if row_year_str:
            acad_year = AcademicYear.objects.filter(college=college, name__iexact=row_year_str).first()
        if not acad_year:
            acad_year = default_year

        # Resolve Semester
        row_sem_str = str(data.get('semester') or '').strip()
        sem = None
        if row_sem_str and prog_class:
            sem = Semester.objects.filter(
                college=college, program_class=prog_class, name__iexact=row_sem_str
            ).first()
        if not sem:
            sem = default_sem
        if not sem and prog_class:
            sem = Semester.objects.filter(college=college, program_class=prog_class, is_open=True).first() or \
                  Semester.objects.filter(college=college, program_class=prog_class).order_by('number').first()

        # Resolve Division
        row_div_str = str(data.get('division') or '').strip()
        div = None
        if row_div_str and prog_class and acad_year:
            div = Division.objects.filter(
                college=college, program_class=prog_class, academic_year=acad_year, name__iexact=row_div_str
            ).first()
        if not div:
            div = default_div
        if not div and prog_class and acad_year:
            div = Division.objects.filter(
                college=college, program_class=prog_class, academic_year=acad_year, is_active=True
            ).first()
        if not div and prog_class:
            div = Division.objects.filter(
                college=college, program_class=prog_class, is_active=True
            ).first()
        if not div and prog_class and acad_year:
            div, _ = Division.objects.get_or_create(
                college=college, program_class=prog_class, academic_year=acad_year,
                defaults={'name': 'Single Class', 'is_active': True}
            )

        if not prog_class:
            errors.append(f'Row {row_number}: No valid program class found for this department.')
            continue
        if not acad_year:
            errors.append(f'Row {row_number}: No valid academic year found.')
            continue
        if not div:
            errors.append(f'Row {row_number}: No division found. Please create or select a division for {prog_class.name}.')
            continue

        rows.append({
            'enrollment_number': enrollment,
            'full_name': full_name,
            'phone': phone,
            'email': email,
            'password': password,
            'program_class_id': prog_class.id,
            'program_class_name': prog_class.name,
            'academic_year_id': acad_year.id,
            'academic_year_name': acad_year.name,
            'semester_id': sem.id if sem else None,
            'semester_name': sem.name if sem else '',
            'division_id': div.id,
            'division_name': div.name,
        })

    workbook.close()
    return rows, errors


@tenant_atomic
def create_students(rows, college, department, temporary_password=None):
    created_or_updated = []
    default_password = temporary_password or 'Pass@1470'

    for data in rows:
        phone = clean_phone_number(data.get('phone', ''))
        enrollment = str(data.get('enrollment_number') or phone).strip()
        full_name = data['full_name'].strip()
        email = str(data.get('email') or '').strip()
        row_password = data.get('password') or default_password

        prog_class = ProgramClass.objects.get(id=data['program_class_id'], college=college)
        acad_year = AcademicYear.objects.get(id=data['academic_year_id'], college=college)
        division = Division.objects.get(id=data['division_id'], college=college)
        semester = None
        if data.get('semester_id'):
            semester = Semester.objects.filter(id=data['semester_id'], college=college).first()

        # Find existing account by phone or enrollment
        account = None
        if phone:
            account = CollegeAccount.objects.filter(college=college, phone_number=phone).first()
        if not account and enrollment:
            account = CollegeAccount.objects.filter(college=college, enrollment_number=enrollment).first()

        if not account:
            account = CollegeAccount(
                college=college,
                role=CollegeAccount.Role.STUDENT,
                enrollment_number=enrollment,
                phone_number=phone or None,
                full_name=full_name,
                email=email,
                department=department,
                is_active=True,
                must_change_password=bool(not data.get('password')),
                visible_password=row_password,
            )
            account.set_password(row_password)
            account.save(using=get_current_database_alias())
        else:
            account.full_name = full_name
            if enrollment:
                account.enrollment_number = enrollment
            if phone:
                account.phone_number = phone
            if email:
                account.email = email
            account.department = department
            account.is_active = True
            if data.get('password'):
                account.set_password(data['password'])
                account.visible_password = data['password']
            account.save(using=get_current_database_alias())

        # Update or create student profile
        profile, _ = StudentProfile.objects.using(get_current_database_alias()).get_or_create(
            account=account,
            defaults={
                'department': department,
                'program_class': prog_class,
                'academic_year': acad_year,
                'division': division,
                'semester': semester,
                'phone': phone,
            }
        )
        profile.department = department
        profile.program_class = prog_class
        profile.academic_year = acad_year
        profile.division = division
        profile.semester = semester
        profile.phone = phone
        profile.save(using=get_current_database_alias())

        # Preserve historical per-semester enrollment record even when promoted later
        if semester and acad_year:
            StudentTermEnrollment.objects.using(get_current_database_alias()).update_or_create(
                student_profile=profile,
                academic_year=acad_year,
                semester=semester,
                defaults={
                    'college': college,
                    'department': department,
                    'program_class': prog_class,
                    'division': division,
                },
            )

        # Auto-enroll in matching active course offerings only when attached to a specific semester
        if semester:
            sync_semester_offerings_and_enrollments(
                college, department, semester, acad_year, student_profile=profile
            )

            matching_courses = CourseOffering.objects.filter(
                college=college,
                department=department,
                program_class=prog_class,
                is_active=True,
            )
            if acad_year:
                matching_courses = matching_courses.filter(
                    Q(academic_year=acad_year) | Q(academic_year__isnull=True)
                )
            matching_courses = matching_courses.filter(
                Q(semester=semester) | Q(semester__isnull=True)
            )

            for offering in matching_courses:
                CourseEnrollment.objects.using(get_current_database_alias()).get_or_create(
                    offering=offering,
                    student_profile=profile,
                    defaults={'student_id': account.id, 'is_active': True},
                )

        created_or_updated.append(profile)

    return created_or_updated


def _unique_offering_code(college, subject_code, academic_year):
    year_tag = academic_year.name if academic_year else 'GEN'
    base = f'{subject_code}-{year_tag}'
    if len(base) > 30:
        base = f'{subject_code[:max(1, 29 - len(year_tag))]}-{year_tag}'[:30]
    candidate = base
    counter = 2
    while CourseOffering.objects.filter(college=college, code=candidate).exists():
        suffix = f'-{counter}'
        candidate = f'{base[:30 - len(suffix)]}{suffix}'
        counter += 1
    return candidate


def _get_or_create_single_offering(
    college, subject, semester, academic_year, code, title, faculty_owner_id=0, assigned_by=None
):
    offering_qs = CourseOffering.objects.filter(
        college=college, subject=subject, semester=semester, code=code,
    )
    offering = offering_qs.filter(academic_year=academic_year).first() if academic_year else offering_qs.first()
    if not offering and academic_year:
        offering = offering_qs.filter(academic_year__isnull=True).first()
        if offering:
            offering.academic_year = academic_year
            offering.save(update_fields=['academic_year'])

    if not offering:
        offering = CourseOffering.objects.create(
            college=college,
            code=_unique_offering_code(college, code, academic_year),
            title=title,
            subject=subject,
            department=subject.department,
            program_class=subject.program_class,
            semester=semester,
            academic_year=academic_year,
            faculty_owner_id=faculty_owner_id or 0,
            status=CourseOffering.Status.PUBLISHED,
            is_active=True,
        )
    else:
        updated_fields = []
        if offering.title != title:
            offering.title = title
            updated_fields.append('title')
        if offering.status != CourseOffering.Status.PUBLISHED:
            offering.status = CourseOffering.Status.PUBLISHED
            updated_fields.append('status')
        if not offering.is_active:
            offering.is_active = True
            updated_fields.append('is_active')
        if faculty_owner_id and offering.faculty_owner_id != faculty_owner_id:
            offering.faculty_owner_id = faculty_owner_id
            updated_fields.append('faculty_owner_id')
        if updated_fields:
            offering.save(update_fields=updated_fields)

    if faculty_owner_id and assigned_by:
        FacultyCourseAssignment.objects.filter(offering=offering).delete()
        FacultyCourseAssignment.objects.create(
            offering=offering, faculty_id=faculty_owner_id, assigned_by=assigned_by
        )

    students_qs = StudentProfile.objects.filter(
        account__college=college,
        department=subject.department,
        semester=semester,
    )
    if academic_year:
        students_qs = students_qs.filter(
            Q(academic_year=academic_year) | Q(academic_year__isnull=True)
        )
    for sp in students_qs:
        CourseEnrollment.objects.get_or_create(
            offering=offering,
            student_profile=sp,
            defaults={'student_id': sp.account_id, 'is_active': True},
        )
    return offering


def ensure_subject_offerings(
    college, subject, semester, academic_year=None,
    faculty_owner_id_th=0, faculty_owner_id_pr=0, assigned_by=None
):
    """Ensure published CourseOfferings (Theory and/or Practical) exist and sync enrollments."""
    if not academic_year:
        academic_year = (
            AcademicYear.objects.filter(college=college, is_current=True).first()
            or AcademicYear.objects.filter(college=college, is_active=True).first()
        )

    offerings = []
    has_th = getattr(subject, 'has_theory', True)
    has_pr = getattr(subject, 'has_practical', False)

    if has_th:
        th_title = subject.name if not has_pr else f"{subject.name} (Theory)"
        existing_th = CourseOffering.objects.filter(
            college=college, subject=subject, semester=semester,
        ).exclude(code__contains='-PR').first()
        code_th = existing_th.code if existing_th else _unique_offering_code(college, subject.code, academic_year)
        off_th = _get_or_create_single_offering(
            college, subject, semester, academic_year,
            code=code_th, title=th_title,
            faculty_owner_id=faculty_owner_id_th or 0, assigned_by=assigned_by
        )
        offerings.append(off_th)

    if has_pr:
        pr_title = f"{subject.name} (Practical)"
        existing_pr = CourseOffering.objects.filter(
            college=college, subject=subject, semester=semester, code__contains='-PR'
        ).first()
        code_pr = existing_pr.code if existing_pr else _unique_offering_code(college, f"{subject.code}-PR", academic_year)
        off_pr = _get_or_create_single_offering(
            college, subject, semester, academic_year,
            code=code_pr, title=pr_title,
            faculty_owner_id=faculty_owner_id_pr or faculty_owner_id_th or 0, assigned_by=assigned_by
        )
        offerings.append(off_pr)

    return offerings


def ensure_subject_offering(
    college, subject, semester, academic_year=None, faculty_owner_id=0, assigned_by=None
):
    """Ensure a published CourseOffering exists for the subject/semester/year and sync enrollments."""
    offings = ensure_subject_offerings(
        college, subject, semester, academic_year=academic_year,
        faculty_owner_id_th=faculty_owner_id, faculty_owner_id_pr=faculty_owner_id, assigned_by=assigned_by
    )
    return offings[0] if offings else None


def sync_semester_offerings_and_enrollments(
    college, department, semester, academic_year=None, student_profile=None
):
    """Ensure every active curriculum Subject has a CourseOffering and student is enrolled."""
    if not (college and department and semester):
        return
    subjects = Subject.objects.filter(
        college=college, department=department, semester=semester, is_active=True
    )
    for sub in subjects:
        offering = ensure_subject_offering(college, sub, semester, academic_year)
        if student_profile:
            CourseEnrollment.objects.get_or_create(
                offering=offering,
                student_profile=student_profile,
                defaults={'student_id': student_profile.account_id, 'is_active': True},
            )


def _match_historical_division(college, department, academic_year, profile):
    """Best-effort match for historical division when backfilling from CourseEnrollment."""
    if not (department and academic_year):
        return None
    if profile.department_id == department.id and profile.academic_year_id == academic_year.id and profile.division_id:
        return profile.division
    divs = list(
        Division.objects.filter(
            college=college,
            program_class__program__department=department,
            academic_year=academic_year,
        ).order_by('name', 'id')
    )
    if not divs:
        return None
    if profile.division_id and profile.division:
        target_name = re.sub(r'(?i)^division\s*', '', profile.division.name.strip()).strip().upper()
        for d in divs:
            d_name = re.sub(r'(?i)^division\s*', '', d.name.strip()).strip().upper()
            if d_name == target_name:
                return d
    return divs[0]


def backfill_term_enrollments(college):
    """Ensure StudentTermEnrollment has entries for all current profiles and CourseEnrollments."""
    for sp in StudentProfile.objects.filter(account__college=college).select_related(
        'department', 'program_class', 'academic_year', 'semester', 'division'
    ):
        if sp.semester and sp.academic_year:
            StudentTermEnrollment.objects.get_or_create(
                student_profile=sp,
                academic_year=sp.academic_year,
                semester=sp.semester,
                defaults={
                    'college': college,
                    'department': sp.department,
                    'program_class': sp.program_class,
                    'division': sp.division,
                },
            )

    enrollments = CourseEnrollment.objects.filter(
        offering__college=college,
        offering__department__isnull=False,
        offering__semester__isnull=False,
        offering__academic_year__isnull=False,
        student_profile__isnull=False,
    ).select_related(
        'offering__department', 'offering__semester', 'offering__academic_year',
        'offering__program_class', 'student_profile', 'student_profile__division',
    )
    div_cache = {}
    for ce in enrollments:
        off = ce.offering
        sp = ce.student_profile
        p_class = off.program_class or off.semester.program_class
        key = (off.department_id, off.academic_year_id, sp.division_id)
        if key not in div_cache:
            div_cache[key] = _match_historical_division(college, off.department, off.academic_year, sp)
        StudentTermEnrollment.objects.get_or_create(
            student_profile=sp,
            academic_year=off.academic_year,
            semester=off.semester,
            defaults={
                'college': college,
                'department': off.department,
                'program_class': p_class,
                'division': div_cache[key],
            },
        )


def list_roll_forward_sources(
    college, target_semester, target_year=None, target_division=None, department=None
):
    """Return semesters with existing students eligible to carry forward without re-uploading Excel."""
    from django.db.models import Count

    if not (college and target_semester):
        return []
    qs = StudentTermEnrollment.objects.filter(college=college)
    if department is not None:
        qs = qs.filter(department=department)

    grouped = (
        qs.values(
            'academic_year_id',
            'academic_year__name',
            'department_id',
            'department__code',
            'department__name',
            'semester_id',
            'semester__name',
            'semester__number',
            'division_id',
            'division__name',
        )
        .annotate(student_count=Count('student_profile_id', distinct=True))
        .filter(student_count__gt=0)
        .order_by('-academic_year__name', 'department__code', 'semester__number', 'division__name')
    )

    target_year_id = target_year.id if target_year else None
    target_div_id = target_division.id if target_division else None
    sources = []
    for row in grouped:
        if (
            row['semester_id'] == target_semester.id
            and row['academic_year_id'] == target_year_id
            and row['division_id'] == target_div_id
        ):
            continue
        div_label = row['division__name'] or 'Class'
        if div_label != 'Class' and not div_label.lower().startswith('division'):
            div_label = f'Division {div_label}'
        div_token = row['division_id'] or 0
        sources.append({
            'key': f"{row['academic_year_id']}:{row['department_id']}:{row['semester_id']}:{div_token}",
            'label': (
                f"{row['academic_year__name']} · {row['department__code']} · "
                f"{row['semester__name']} · {div_label} ({row['student_count']} students)"
            ),
            'student_count': row['student_count'],
            'semester_name': row['semester__name'],
            'department_code': row['department__code'],
        })
    return sources


@tenant_atomic
def roll_forward_students_to_semester(
    college,
    source_year,
    source_dept,
    source_semester,
    target_year,
    target_dept,
    target_semester,
    target_division=None,
    source_division=None,
):
    """Carry forward existing students to a new semester without re-uploading Excel or resetting passwords.

    Preserves all historical StudentTermEnrollment, CourseEnrollment, quiz, grade, and attendance rows
    attached to the source semester.
    """
    alias = get_current_database_alias()
    term_qs = StudentTermEnrollment.objects.using(alias).filter(
        college=college,
        academic_year=source_year,
        department=source_dept,
        semester=source_semester,
    )
    if source_division is not None:
        term_qs = term_qs.filter(division=source_division)
    else:
        term_qs = term_qs.filter(division__isnull=True)

    profile_ids = list(term_qs.values_list('student_profile_id', flat=True).distinct())
    if not profile_ids:
        fallback_qs = StudentProfile.objects.using(alias).filter(
            account__college=college,
            academic_year=source_year,
            department=source_dept,
            semester=source_semester,
        )
        if source_division is not None:
            fallback_qs = fallback_qs.filter(division=source_division)
        else:
            fallback_qs = fallback_qs.filter(division__isnull=True)
        profile_ids = list(fallback_qs.values_list('id', flat=True))

    if not profile_ids:
        return 0, 0

    existing_target_ids = set(
        StudentTermEnrollment.objects.using(alias)
        .filter(
            college=college,
            academic_year=target_year,
            semester=target_semester,
            student_profile_id__in=profile_ids,
        )
        .values_list('student_profile_id', flat=True)
    )

    profiles = list(
        StudentProfile.objects.using(alias)
        .filter(id__in=profile_ids, account__college=college, account__is_active=True)
        .select_related('account')
    )
    moved_count = 0
    skipped_count = 0
    new_enrollments = []
    updated_profiles = []
    for profile in profiles:
        if profile.id in existing_target_ids:
            skipped_count += 1
            continue
        new_enrollments.append(
            StudentTermEnrollment(
                college=college,
                student_profile=profile,
                academic_year=target_year,
                department=target_dept,
                program_class=target_semester.program_class,
                semester=target_semester,
                division=target_division,
            )
        )
        profile.department = target_dept
        profile.academic_year = target_year
        profile.program_class = target_semester.program_class
        profile.semester = target_semester
        profile.division = target_division
        updated_profiles.append(profile)
        moved_count += 1

    if new_enrollments:
        StudentTermEnrollment.objects.using(alias).bulk_create(
            new_enrollments, ignore_conflicts=True
        )
    if updated_profiles:
        StudentProfile.objects.using(alias).bulk_update(
            updated_profiles,
            ['department', 'academic_year', 'program_class', 'semester', 'division'],
        )
        sync_semester_offerings_and_enrollments(
            college, target_dept, target_semester, target_year
        )

    return moved_count, skipped_count


def normalize_division_name(raw_name):
    """Normalize inputs like 'a', 'A', 'div a', or 'Division a' to 'Division A'."""
    import re

    clean = (raw_name or '').strip()
    if not clean:
        return ''
    stripped = re.sub(r'(?i)^(division|div\.?)\s*', '', clean).strip()
    if not stripped:
        return clean.title()
    return f'Division {stripped.upper()}'


def ensure_department_semesters(college, department):
    """Idempotently ensure a department has default Program, ProgramClass, and Semester rows."""
    if not (college and department):
        return []
    alias = get_current_database_alias()
    is_fy = (department.code or '').upper() == 'FY'
    prog_code = f'{department.code}-PROG'[:30]
    program = Program.objects.using(alias).filter(college=college, department=department).first()
    if program is None:
        program, _ = Program.objects.using(alias).get_or_create(
            college=college,
            code=prog_code,
            defaults={
                'department': department,
                'name': department.name,
                'duration_years': 1 if is_fy else 3,
                'is_active': True,
            },
        )
    if is_fy:
        class_specs = [(1, 'FY', (1, 2))]
    else:
        class_specs = [
            (2, 'SY', (3, 4)),
            (3, 'TY', (5, 6)),
            (4, 'LY', (7, 8)),
        ]
    created_semesters = []
    for seq, class_label, sem_nums in class_specs:
        pclass, _ = ProgramClass.objects.using(alias).get_or_create(
            college=college,
            program=program,
            sequence=seq,
            defaults={'name': class_label},
        )
        for num in sem_nums:
            sem, _ = Semester.objects.using(alias).get_or_create(
                college=college,
                program_class=pclass,
                number=num,
                defaults={
                    'name': f'Semester {num} ({class_label})',
                    'is_open': False,
                    'is_active': True,
                },
            )
            created_semesters.append(sem)
    return created_semesters


def list_division_students(college, department, academic_year, division=None):
    """Return distinct StudentProfile rows belonging to a division (current or historical)."""
    if not (college and department):
        return []
    term_qs = StudentTermEnrollment.objects.filter(college=college, department=department)
    cur_qs = StudentProfile.objects.filter(account__college=college, department=department)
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
    if not ids:
        return []
    return list(
        StudentProfile.objects.filter(id__in=ids, account__college=college)
        .select_related('account', 'semester', 'division')
        .order_by('account__enrollment_number', 'account__username', 'id')
    )


@tenant_atomic
def attach_unassigned_division_students_to_semester(college, department, semester):
    """Attach students uploaded at Division level (semester=None) when a semester opens."""
    if not (college and department and semester):
        return 0
    alias = get_current_database_alias()
    waiting_profiles = list(
        StudentProfile.objects.using(alias)
        .filter(
            account__college=college,
            account__is_active=True,
            department=department,
            semester__isnull=True,
            academic_year__is_active=True,
        )
        .select_related('academic_year', 'division')
    )
    if not waiting_profiles:
        return 0

    new_terms = []
    years_touched = set()
    for sp in waiting_profiles:
        sp.semester = semester
        sp.program_class = semester.program_class
        years_touched.add(sp.academic_year_id)
        new_terms.append(
            StudentTermEnrollment(
                college=college,
                student_profile=sp,
                academic_year=sp.academic_year,
                department=department,
                program_class=semester.program_class,
                semester=semester,
                division=sp.division,
            )
        )
    StudentProfile.objects.using(alias).bulk_update(waiting_profiles, ['semester', 'program_class'])
    StudentTermEnrollment.objects.using(alias).bulk_create(new_terms, ignore_conflicts=True)
    for year_id in years_touched:
        year_obj = AcademicYear.objects.using(alias).filter(id=year_id, college=college).first()
        if year_obj:
            sync_semester_offerings_and_enrollments(college, department, semester, year_obj)
    return len(waiting_profiles)


@tenant_atomic
def bulk_update_semester_status(college, mode, semester_number=None, department_id=None):
    """Bulk activate or close semesters atomically across classes or all active departments.

    Supported modes: 'odd', 'even', 'class_all_branches', 'close_all'.
    Returns (opened_count, closed_count, attached_students_count).
    """
    from django.utils import timezone
    from ..models import Department

    alias = get_current_database_alias()
    now = timezone.now()
    depts = list(Department.objects.using(alias).filter(college=college, is_active=True))
    if department_id:
        depts = [d for d in depts if d.id == int(department_id)]
    for dept in depts:
        ensure_department_semesters(college, dept)

    dept_ids = [d.id for d in depts]
    if not dept_ids:
        return 0, 0, 0

    all_sems = list(
        Semester.objects.using(alias)
        .filter(college=college, program_class__program__department_id__in=dept_ids)
        .select_related('program_class__program__department')
    )

    to_open = []
    to_close = []
    if mode == 'close_all':
        to_close = [s for s in all_sems if s.is_open]
    elif mode == 'set_single_global' and semester_number in (1, 2, 3, 4, 5, 6, 7, 8):
        target_num = int(semester_number)
        for s in all_sems:
            is_fy = (s.program_class.program.department.code or '').upper() == 'FY'
            matches_target = (s.number == target_num) and (is_fy if target_num in (1, 2) else not is_fy)
            if matches_target:
                if not s.is_open:
                    to_open.append(s)
            elif s.is_open:
                to_close.append(s)
    elif mode == 'close_fy':
        to_close = [
            s for s in all_sems
            if (s.program_class.program.department.code or '').upper() == 'FY' and s.is_open
        ]
    elif mode == 'set_fy' and semester_number in (1, 2):
        target_num = int(semester_number)
        for s in all_sems:
            if (s.program_class.program.department.code or '').upper() != 'FY':
                continue
            if s.number == target_num:
                if not s.is_open:
                    to_open.append(s)
            elif s.is_open:
                to_close.append(s)
    elif mode == 'set_branches' and semester_number in (3, 4, 5, 6, 7, 8):
        target_num = int(semester_number)
        for s in all_sems:
            if (s.program_class.program.department.code or '').upper() == 'FY':
                continue
            if s.number == target_num:
                if not s.is_open:
                    to_open.append(s)
            elif s.is_open:
                to_close.append(s)
    elif mode == 'odd':
        for s in all_sems:
            if s.number in (1, 3, 5, 7):
                if not s.is_open:
                    to_open.append(s)
            elif s.is_open:
                to_close.append(s)
    elif mode == 'even':
        for s in all_sems:
            if s.number in (2, 4, 6, 8):
                if not s.is_open:
                    to_open.append(s)
            elif s.is_open:
                to_close.append(s)
    elif mode == 'class_all_branches' and semester_number:
        target_num = int(semester_number)
        target_pair = {target_num, target_num + 1 if target_num % 2 == 1 else target_num - 1}
        for s in all_sems:
            if s.number == target_num:
                if not s.is_open:
                    to_open.append(s)
            elif s.number in target_pair and s.is_open:
                to_close.append(s)
    else:
        return 0, 0, 0

    if to_close:
        Semester.objects.using(alias).filter(id__in=[s.id for s in to_close]).update(
            is_open=False, closed_at=now
        )
    attached = 0
    if to_open:
        Semester.objects.using(alias).filter(id__in=[s.id for s in to_open]).update(
            is_open=True, closed_at=None
        )
        for s in to_open:
            attached += attach_unassigned_division_students_to_semester(
                college, s.program_class.program.department, s
            )
    return len(to_open), len(to_close), attached
