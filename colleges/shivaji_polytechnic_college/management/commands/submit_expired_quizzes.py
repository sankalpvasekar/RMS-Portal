from django.core.management.base import BaseCommand

from colleges.shivaji_polytechnic_college.quizzes.services import submit_expired_attempts


class Command(BaseCommand):
    help = 'Auto-submit in-progress college quiz attempts whose server deadline has passed.'

    def handle(self, *args, **options):
        count = submit_expired_attempts()
        self.stdout.write(self.style.SUCCESS(f'Auto-submitted {count} expired quiz attempt(s).'))
