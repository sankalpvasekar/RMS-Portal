from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import connections
from django.db.models import Q
from django.utils import timezone

from config.tenant_context import (
    CollegeTenant,
    college_database_ready,
    register_college_database,
    reset_current_tenant,
    set_current_tenant,
)
from colleges.shivaji_polytechnic_college.models import CourseEnrollment, StudentProfile
from colleges.shivaji_polytechnic_college.quizzes.models import Quiz, QuizNotification
from home.models import CollegeRegistry


class Command(BaseCommand):
    help = 'Create in-app reminders for published quizzes starting soon.'

    def add_arguments(self, parser):
        parser.add_argument('--within-minutes', type=int, default=60)

    def handle(self, *_args, **options):
        if _args:
            raise CommandError('This command does not accept positional arguments.')
        minutes = options['within_minutes']
        if minutes <= 0:
            raise CommandError('--within-minutes must be a positive integer.')
        now = timezone.now()
        count = 0
        for college in CollegeRegistry.objects.filter(is_active=True).only(
            'college_id', 'name', 'db_name'
        ):
            if not college_database_ready(college):
                self.stderr.write(
                    self.style.WARNING(
                        f'Skipping {college.name}: its database is not ready.'
                    )
                )
                continue
            alias = register_college_database(college)
            tenant_token = set_current_tenant(CollegeTenant(
                college_id=college.college_id,
                slug=college.url_slug,
                database_alias=alias,
            ))
            try:
                quizzes = Quiz.objects.using(alias).filter(
                    status__in=(Quiz.Status.PUBLISHED, Quiz.Status.SCHEDULED),
                    starts_at__gt=now,
                    starts_at__lte=now + timedelta(minutes=minutes),
                ).select_related('course_offering')
                for quiz in quizzes:
                    enrollments = CourseEnrollment.objects.using(alias).filter(
                        offering=quiz.course_offering, is_active=True,
                    )
                    profile_ids = enrollments.exclude(
                        student_profile__isnull=True
                    ).values_list('student_profile_id', flat=True)
                    legacy_ids = enrollments.filter(
                        student_profile__isnull=True
                    ).values_list('student_id', flat=True)
                    students = StudentProfile.objects.using(alias).filter(
                        Q(id__in=profile_ids) | Q(account_id__in=legacy_ids)
                    ).distinct()
                    key = f'upcoming:{quiz.starts_at.isoformat()}'
                    manager = QuizNotification.objects.using(alias)
                    for student in students:
                        _, created = manager.get_or_create(
                            recipient=student, quiz=quiz, event_key=key,
                            defaults={
                                'college': quiz.college,
                                'notification_type': QuizNotification.Type.UPCOMING,
                                'message': f'{quiz.title} starts soon.',
                            },
                        )
                        count += int(created)
            finally:
                reset_current_tenant(tenant_token)
                connections[alias].close()
        self.stdout.write(self.style.SUCCESS(f'Created {count} upcoming quiz reminder(s).'))
