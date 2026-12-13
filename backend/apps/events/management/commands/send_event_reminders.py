from django.core.management.base import BaseCommand

from apps.events.guests import resume_deliveries, send_due_reminders


class Command(BaseCommand):
    help = ('Email guests the day before and ~2 hours before their event, and finish guest SMS cut short by a '
            'restart (run every 10 minutes).')

    def handle(self, *args, **options):
        self.stdout.write(f'{send_due_reminders()} reminder emails sent')
        self.stdout.write(f'{resume_deliveries()} queued SMS finished')
