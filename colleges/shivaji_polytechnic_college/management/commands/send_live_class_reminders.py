from django.core.management.base import BaseCommand
from ...live_classes.services import send_reminders


class Command(BaseCommand):
    help = 'Create deduplicated in-app live-class reminders at the 24-hour and 1-hour thresholds.'

    def handle(self,*args,**options):
        self.stdout.write(f'Created {send_reminders()} live-class reminder(s).')
