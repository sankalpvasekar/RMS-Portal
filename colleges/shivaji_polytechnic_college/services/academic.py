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
    ProgramClass, Semester, StudentProfile,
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

        # Auto-enroll in matching active course offerings
        matching_courses = CourseOffering.objects.filter(
            college=college,
            department=department,
            program_class=prog_class,
            is_active=True,
        )
        if semester:
            matching_courses = matching_courses.filter(
                Q(semester=semester) | Q(semester__isnull=True)
            )

        for offering in matching_courses:
            CourseEnrollment.objects.using(get_current_database_alias()).get_or_create(
                offering=offering,
                student_profile=profile,
                defaults={'student_id': account.id},
            )

        created_or_updated.append(profile)

    return created_or_updated
