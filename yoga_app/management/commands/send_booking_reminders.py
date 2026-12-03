"""Send 24-hour reminders for confirmed consultant bookings.

Run this from a PythonAnywhere scheduled task, for example hourly:

    python manage.py send_booking_reminders
"""
import logging

from django.conf import settings
from django.core.management.base import BaseCommand

from yoga_app.services.booking_service import BookingService
from yoga_app.tasks import send_booking_reminder_email

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Send reminder emails for confirmed sessions starting soon.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Report eligible bookings without sending anything.',
        )
        parser.add_argument(
            '--hours',
            type=int,
            default=None,
            help=(
                'Reminder window in hours '
                f'(default: {settings.BOOKING_REMINDER_HOURS}).'
            ),
        )

    def handle(self, *args, **options):
        hours = options['hours']
        candidates = BookingService.reminder_candidates(hours=hours)
        total = candidates.count()

        if options['dry_run']:
            self.stdout.write(
                self.style.SUCCESS(
                    f'Would send {total} booking reminder(s) within '
                    f'{hours or settings.BOOKING_REMINDER_HOURS} hours.'
                )
            )
            return

        sent = 0
        skipped = 0
        failed = 0
        for booking in candidates:
            try:
                if send_booking_reminder_email(booking.id):
                    sent += 1
                else:
                    skipped += 1
            except Exception as exc:  # pragma: no cover - defensive
                failed += 1
                logger.exception(
                    'Booking reminder failed for #%s: %s', booking.id, exc
                )

        self.stdout.write(
            self.style.SUCCESS(
                f'Sent {sent} reminder(s); skipped {skipped}; failed {failed}.'
            )
        )
