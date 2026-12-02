"""Release consultant slots whose payment hold has expired.

Run this from a PythonAnywhere scheduled task, for example hourly:

    python manage.py release_expired_slot_holds
"""
from django.core.management.base import BaseCommand

from yoga_app.services.booking_service import BookingService


class Command(BaseCommand):
    help = 'Release consultant slots whose payment hold has expired.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Report what would be released without changing anything.',
        )

    def handle(self, *args, **options):
        result = BookingService.release_expired_holds(
            dry_run=options['dry_run']
        )
        prefix = 'Would release' if options['dry_run'] else 'Released'
        self.stdout.write(
            self.style.SUCCESS(
                f"{prefix} {result['slots_released']} slot(s); "
                f"{'would cancel' if options['dry_run'] else 'cancelled'} "
                f"{result['bookings_cancelled']} pending booking(s)."
            )
        )
