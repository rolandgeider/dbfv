"""Delete old entries of the API access log (APIAccessLog)."""

# Standard Library
from datetime import timedelta

# Django
from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

# dbfv
from api.models import APIAccessLog


class Command(BaseCommand):
    help = ('Löscht Einträge im API-Zugriffsverlauf, die älter als API_ACCESS_LOG_DAYS '
            '(Standard 180) Tage sind. Für einen täglichen Cronjob gedacht.')

    def add_arguments(self, parser):
        parser.add_argument('--days', type=int, default=None,
                            help='Aufbewahrungsfrist in Tagen (überschreibt die Einstellung)')

    def handle(self, *args, **options):
        days = options['days']
        if days is None:
            days = getattr(settings, 'API_ACCESS_LOG_DAYS', 180)
        if days < 1:
            self.stderr.write('Die Aufbewahrungsfrist muss mindestens einen Tag betragen.')
            return
        cutoff = timezone.now() - timedelta(days=days)
        deleted, _ = APIAccessLog.objects.filter(created_at__lt=cutoff).delete()
        self.stdout.write(f'{deleted} API-Zugriffe älter als {days} Tage gelöscht.')
