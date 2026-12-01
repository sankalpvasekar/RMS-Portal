"""Shared, college-local authorization for reporting, registers and live classes."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.utils import timezone
from config.tenant_context import get_current_college_id, get_current_database_alias
from ..models import CourseOffering, CourseEnrollment, FacultyCourseAssignment, StudentProfile

def account_access(actor):
    if (actor._state.db != get_current_database_alias() or not actor.is_active
            or not actor.college.is_active or actor.college.college_id != get_current_college_id()):
        raise PermissionDenied


def roster(offering, division=None):
    enrollments = CourseEnrollment.objects.filter(offering=offering, is_active=True)
    query = StudentProfile.objects.filter(
        Q(pk__in=enrollments.values('student_profile_id')) |
        Q(account_id__in=enrollments.filter(student_profile__isnull=True).values('student_id')),
        account__college=offering.college, account__role='student', account__is_active=True,
    )
    if offering.department_id:
        query = query.filter(department_id=offering.department_id)
    if division:
        query = query.filter(division=division)
    return query.select_related('account', 'division').distinct().order_by('account__full_name', 'pk')


def visible_offerings(actor):
    account_access(actor)
    query = CourseOffering.objects.filter(college=actor.college, is_active=True)
    if actor.role == 'admin':
        pass
    elif actor.role == 'hod':
        if not actor.department_id:
            return query.none()
        query = query.filter(department_id=actor.department_id)
    elif actor.role == 'faculty':
        assigned = FacultyCourseAssignment.objects.filter(faculty=actor).values('offering_id')
        query = query.filter(Q(faculty_owner_id=actor.pk) | Q(pk__in=assigned))
        query = query.filter(Q(department_id=actor.department_id) | Q(department__isnull=True))
    elif actor.role == 'student':
        profile = StudentProfile.objects.filter(account=actor).first()
        if not profile:
            return query.none()
        enrollments = CourseEnrollment.objects.filter(
            Q(student_profile=profile) | Q(student_profile__isnull=True, student_id=actor.pk), is_active=True,
        )
        query = query.filter(Q(status='published') | Q(status='scheduled',scheduled_at__lte=timezone.now()))
        query = query.filter(pk__in=enrollments.values('offering_id')).filter(
            Q(department_id=profile.department_id) | Q(department__isnull=True))
    else:
        return query.none()
    return query.select_related('department', 'academic_year', 'semester', 'program_class', 'subject')


def course_access(offering, actor, *, write=False):
    account_access(actor)
    if (offering._state.db != get_current_database_alias()
            or offering.college_id != actor.college_id
            or not visible_offerings(actor).filter(pk=offering.pk).exists()):
        raise PermissionDenied
    if write and actor.role != 'faculty':
        raise PermissionDenied


def student_access(offering, actor, student):
    course_access(offering, actor)
    if actor.role == 'student' and student.account_id != actor.pk:
        raise PermissionDenied
    if not roster(offering).filter(pk=student.pk).exists():
        raise PermissionDenied


def validate_division(offering, division):
    if division and (division.college_id != offering.college_id or
                     division.program_class_id != offering.program_class_id or
                     division.academic_year_id != offering.academic_year_id):
        raise ValidationError('Select a division in this course class and academic year.')


def filtered_offerings(actor, filters):
    query = visible_offerings(actor)
    for field in ('academic_year', 'semester', 'program_class', 'department', 'offering'):
        value = filters.get(field)
        if value:
            try:
                value = int(value)
                if value <= 0:
                    raise ValueError()
            except (ValueError, TypeError):
                raise ValidationError('Invalid academic filter.')
            query = query.filter(**{('pk' if field == 'offering' else field + '_id'): value})
    return query.order_by('academic_year__name', 'code')
