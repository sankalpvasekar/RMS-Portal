import logging
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone
from colleges.shivaji_polytechnic_college.models import StudentImportPreview

logger = logging.getLogger('scheduler')


class Command(BaseCommand):
    help = 'Executes a single cycle of all periodic collegiate background jobs.'

    def handle(self, *args, **options):
        self.stdout.write(self.style.NOTICE(f"[{timezone.now()}] Starting collegiate scheduler run..."))

        # 1. Submit expired quizzes
        try:
            call_command('submit_expired_quizzes')
        except Exception as e:
            self.stderr.write(f"Error submitting expired quizzes: {e}")

        # 2. Upcoming quiz reminders
        try:
            call_command('send_upcoming_quiz_reminders')
        except Exception as e:
            self.stderr.write(f"Error sending quiz reminders: {e}")

        # 3. Assignment reminders
        try:
            call_command('send_assignment_reminders')
        except Exception as e:
            self.stderr.write(f"Error sending assignment reminders: {e}")

        # 4. Live class reminders
        try:
            call_command('send_live_class_reminders')
        except Exception as e:
            self.stderr.write(f"Error sending live class reminders: {e}")

        # 5. Cleanup expired student previews
        try:
            deleted_count, _ = StudentImportPreview.objects.filter(expires_at__lte=timezone.now()).delete()
            self.stdout.write(self.style.SUCCESS(f"Cleaned up {deleted_count} expired student import preview(s)."))
        except Exception as e:
            self.stderr.write(f"Error cleaning up previews: {e}")

        self.stdout.write(self.style.SUCCESS(f"[{timezone.now()}] Scheduler run completed successfully."))
