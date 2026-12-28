"""Shared O(1) indexed tenant authentication service."""
import re
from django.db.models import Q

from ..models import CollegeAccount, Semester, StudentTermEnrollment


def authenticate_college_account(college, identifier, password):
    """Authenticate an active account in the current tenant database.

    Rules:
    - Admin, HOD, and Faculty sign in strictly by email address.
    - Students sign in strictly by phone number.
    - Username, employee ID, and enrollment number login are disabled.
    """
    identifier = (identifier or '').strip()
    if not identifier or not password or college is None:
        return None, 'Invalid credentials or inactive account.'

    staff_roles = (
        CollegeAccount.Role.ADMIN,
        CollegeAccount.Role.HOD,
        CollegeAccount.Role.FACULTY,
    )
    account = None

    if '@' in identifier:
        # Staff (Admin / HOD / Faculty) strictly authenticate by email
        candidates = list(
            CollegeAccount.objects.filter(
                college=college,
                is_active=True,
                role__in=staff_roles,
                email__iexact=identifier,
            )[:5]
        )
        for candidate in candidates:
            if candidate.email and identifier.lower() == candidate.email.lower():
                if candidate.check_password(password):
                    account = candidate
                    break
    else:
        # Students strictly authenticate by phone number
        digits_only = re.sub(r'\D', '', identifier)
        if not digits_only or len(digits_only) < 10:
            return None, 'Use your registered email (Staff/Admin) or 10-digit phone number (Student).'
        tail = digits_only[-10:]
        candidates = list(
            CollegeAccount.objects.filter(
                college=college,
                is_active=True,
                role=CollegeAccount.Role.STUDENT,
            )
            .select_related('student_profile')
            .filter(
                Q(phone_number=identifier)
                | Q(phone_number__endswith=tail)
                | Q(student_profile__phone__endswith=tail)
            )[:10]
        )
        for candidate in candidates:
            cand_phone = candidate.phone_number or getattr(
                getattr(candidate, 'student_profile', None), 'phone', ''
            )
            cand_phone_digits = re.sub(r'\D', '', cand_phone) if cand_phone else ''
            if cand_phone_digits and cand_phone_digits[-10:] == tail:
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
