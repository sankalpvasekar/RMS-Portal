"""Shared O(1) indexed tenant authentication service."""
import re
from django.db.models import Q

from ..models import CollegeAccount, Semester, StudentTermEnrollment


def authenticate_college_account(college, identifier, password):
    """Authenticate an active account in the current tenant database.

    Returns ``(account, error_message)``. Uses indexed SQL queries first to avoid
    scanning every account under concurrent multi-user logins.
    """
    identifier = (identifier or '').strip()
    if not identifier or not password or college is None:
        return None, 'Invalid credentials or inactive account.'

    digits_only = re.sub(r'\D', '', identifier)
    lookup = (
        Q(username=identifier)
        | Q(email__iexact=identifier)
        | Q(employee_id=identifier)
        | Q(enrollment_number=identifier)
        | Q(phone_number=identifier)
    )
    candidates = list(
        CollegeAccount.objects.filter(college=college, is_active=True)
        .select_related('student_profile')
        .filter(lookup)[:10]
    )
    if not candidates and digits_only:
        tail = digits_only[-10:]
        candidates = list(
            CollegeAccount.objects.filter(college=college, is_active=True)
            .select_related('student_profile')
            .filter(
                Q(phone_number__endswith=tail)
                | Q(student_profile__phone__endswith=tail)
            )[:10]
        )

    account = None
    for candidate in candidates:
        cand_phone = candidate.phone_number or getattr(
            getattr(candidate, 'student_profile', None), 'phone', ''
        )
        cand_phone_digits = re.sub(r'\D', '', cand_phone) if cand_phone else ''
        phone_match = bool(
            cand_phone
            and (
                identifier == cand_phone
                or (digits_only and cand_phone_digits and digits_only == cand_phone_digits)
            )
        )
        if (
            phone_match
            or identifier == candidate.username
            or identifier.lower() == candidate.email.lower()
            or identifier == candidate.employee_id
            or identifier == candidate.enrollment_number
        ):
            if candidate.check_password(password):
                account = candidate
                break

    if not account:
        return None, 'Invalid credentials or inactive account.'

    if account.role == CollegeAccount.Role.STUDENT:
        profile = getattr(account, 'student_profile', None)
        if not profile:
            return None, 'Invalid credentials or student account is not enrolled in an active class.'
        if profile.academic_year and not profile.academic_year.is_active:
            return None, f'Invalid login: Academic Batch {profile.academic_year.name} is currently closed.'
        if not profile.semester or not profile.semester.is_open or not profile.semester.is_active:
            has_open_enrollment = StudentTermEnrollment.objects.filter(
                college=college,
                student_profile=profile,
                academic_year__is_active=True,
                semester__is_open=True,
                semester__is_active=True,
            ).exists()
            if not has_open_enrollment:
                return None, 'Invalid credentials or no active semester is currently open for your account.'

    return account, None
