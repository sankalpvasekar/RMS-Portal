from datetime import timedelta
from django.utils import timezone
from django.db.models import Q
from ..models import (
    TopicProgress, LearningProgress, CourseEnrollment, CourseOffering,
)
from ..quizzes.models import QuizAttempt, Quiz
from ..assignments.models import AssignmentVersion, Assignment
from ..live_classes.models import LiveClassVisit, LiveClass
from .models import StudyGoal, StudentTask, StudentCourseNote, StudentActivityLog


def log_student_activity(student_profile, activity_type, description, reference_id=None):
    return StudentActivityLog.objects.create(
        student=student_profile,
        activity_type=activity_type,
        description=description,
        reference_id=reference_id,
    )


def calculate_learning_streak(student_profile):
    """
    Computes current and max learning streak from actual qualifying database activity.
    Qualifying activities:
    - Topic completion
    - Quiz submission
    - Assignment submission version
    - Live class visit
    - Learning resource completion
    """
    qualifying_dates = set()

    # 1. TopicProgress
    for dt in TopicProgress.objects.filter(student=student_profile).values_list('completed_at', flat=True):
        if dt:
            qualifying_dates.add(timezone.localtime(dt).date())

    # 2. Quiz attempts
    for dt in QuizAttempt.objects.filter(
        student=student_profile, state='submitted'
    ).values_list('submitted_at', flat=True):
        if dt:
            qualifying_dates.add(timezone.localtime(dt).date())

    # 3. Assignment versions
    for dt in AssignmentVersion.objects.filter(
        submission__student=student_profile
    ).values_list('submitted_at', flat=True):
        if dt:
            qualifying_dates.add(timezone.localtime(dt).date())

    # 4. Live class visits
    for dt in LiveClassVisit.objects.filter(student=student_profile).values_list('joined_at', flat=True):
        if dt:
            qualifying_dates.add(timezone.localtime(dt).date())

    # 5. Resource progress
    if hasattr(student_profile, 'account') and student_profile.account:
        for dt in LearningProgress.objects.filter(
            student_id=student_profile.account.id, completed=True
        ).values_list('completed_at', flat=True):
            if dt:
                qualifying_dates.add(timezone.localtime(dt).date())

    sorted_dates = sorted(qualifying_dates)
    if not sorted_dates:
        return {'current_streak': 0, 'max_streak': 0, 'qualifying_days_count': 0, 'active_today': False}

    today = timezone.localdate()
    yesterday = today - timedelta(days=1)
    active_today = today in qualifying_dates

    # Calculate current streak ending today or yesterday
    current_streak = 0
    check_date = today if active_today else yesterday
    while check_date in qualifying_dates:
        current_streak += 1
        check_date -= timedelta(days=1)

    # Calculate max streak across all history
    max_streak = 0
    temp_streak = 0
    prev_date = None
    for d in sorted_dates:
        if prev_date is None or d == prev_date + timedelta(days=1):
            temp_streak += 1
        elif d > prev_date + timedelta(days=1):
            temp_streak = 1
        if temp_streak > max_streak:
            max_streak = temp_streak
        prev_date = d

    return {
        'current_streak': current_streak,
        'max_streak': max_streak,
        'qualifying_days_count': len(sorted_dates),
        'active_today': active_today,
    }


def get_student_upcoming_deadlines(student_profile):
    """Gathers upcoming published quiz and assignment deadlines for student enrolled courses."""
    enrolled_offerings = CourseOffering.objects.filter(
        courseenrollment__student_profile=student_profile,
        courseenrollment__is_active=True,
        is_active=True,
    )
    now = timezone.now()
    two_weeks = now + timedelta(days=14)

    # Upcoming quizzes
    quizzes = Quiz.objects.filter(
        course_offering__in=enrolled_offerings,
        status='published',
        ends_at__gte=now,
        ends_at__lte=two_weeks,
    ).order_by('ends_at')

    # Upcoming assignments
    assignments = Assignment.objects.filter(
        offering__in=enrolled_offerings,
        status='published',
        deadline__gte=now,
        deadline__lte=two_weeks,
    ).order_by('deadline')

    deadlines = []
    for q in quizzes:
        deadlines.append({
            'type': 'quiz',
            'title': q.title,
            'course': q.course_offering.title,
            'deadline': q.ends_at,
            'url_name': 'college_001:student_quiz_detail',
            'pk': q.pk,
        })
    for a in assignments:
        deadlines.append({
            'type': 'assignment',
            'title': a.title,
            'course': a.offering.title,
            'deadline': a.deadline,
            'url_name': 'college_001:assignment_detail',
            'pk': a.pk,
        })

    deadlines.sort(key=lambda x: x['deadline'])
    return deadlines


def get_student_upcoming_live_classes(student_profile):
    """Gathers scheduled live classes for enrolled courses in student division."""
    enrolled_offerings = CourseOffering.objects.filter(
        courseenrollment__student_profile=student_profile,
        courseenrollment__is_active=True,
        is_active=True,
    )
    now = timezone.now()
    return LiveClass.objects.filter(
        offering__in=enrolled_offerings,
        status='scheduled',
        starts_at__gte=now - timedelta(hours=2),
    ).filter(
        Q(division__isnull=True) | Q(division=student_profile.division)
    ).order_by('starts_at')[:5]
