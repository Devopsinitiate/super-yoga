"""Check that a deployment is ready to take booking payments.

Run this before reloading the app after a deploy:

    python manage.py booking_readiness

Use ``--strict`` in deploy scripts to fail the deploy when a blocking check
fails. ``--skip-db`` skips the pending-migration check, which is useful when
the database is temporarily unavailable.
"""
from django.core.management.base import BaseCommand

from yoga_app.services.readiness import (
    STATUS_ERROR,
    STATUS_MANUAL,
    STATUS_OK,
    STATUS_WARN,
    blocking_checks,
    run_readiness_checks,
)

STYLE_BY_STATUS = {
    STATUS_OK: 'SUCCESS',
    STATUS_WARN: 'WARNING',
    STATUS_ERROR: 'ERROR',
    STATUS_MANUAL: 'HTTP_INFO',
}

LABEL_BY_STATUS = {
    STATUS_OK: '[ OK ]',
    STATUS_WARN: '[WARN]',
    STATUS_ERROR: '[FAIL]',
    STATUS_MANUAL: '[INFO]',
}


class Command(BaseCommand):
    help = 'Verify environment, payment, email and migration readiness.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--strict',
            action='store_true',
            help='Exit with status 1 when a blocking check fails.',
        )
        parser.add_argument(
            '--skip-db',
            action='store_true',
            help='Skip the pending-migration database check.',
        )

    def handle(self, *args, **options):
        checks = run_readiness_checks(
            include_migrations=not options['skip_db']
        )

        for check in checks:
            style = getattr(self.style, STYLE_BY_STATUS[check.status])
            self.stdout.write(
                style(f'{LABEL_BY_STATUS[check.status]} {check.label}: '
                      f'{check.detail}')
            )

        blocking = blocking_checks(checks)
        if blocking:
            self.stdout.write(
                self.style.ERROR(
                    f'{len(blocking)} blocking readiness issue(s) found.'
                )
            )
            if options['strict']:
                raise SystemExit(1)
            return

        self.stdout.write(
            self.style.SUCCESS('Booking Phase 1 readiness checks passed.')
        )
