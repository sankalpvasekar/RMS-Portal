from django.core.management.base import BaseCommand
from ...assignments.services import send_reminders


class Command(BaseCommand):
    help = 'Create deduplicated in-app assignment reminders at the 24-hour and 1-hour thresholds.'
    def handle(self,*args,**options):
        self.stdout.write(f'Created {send_reminders()} assignment reminder(s).')
