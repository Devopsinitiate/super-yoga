"""Deployment readiness checks for the Phase 1 booking/payment flow.

The checks are intentionally read-only. They can be run from a management
command before a deploy or after the environment has been updated, and they
never mutate the database or the filesystem.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

STATUS_OK = 'ok'
STATUS_WARN = 'warn'
STATUS_ERROR = 'error'
STATUS_MANUAL = 'manual'

PLACEHOLDER_SECRETS = ('your-secret-key-here', 'change-me', 'changeme')


@dataclass(frozen=True)
class ReadinessCheck:
    key: str
    label: str
    status: str
    detail: str

    @property
    def is_blocking(self):
        return self.status == STATUS_ERROR


def _check(key, label, status, detail):
    return ReadinessCheck(key=key, label=label, status=status, detail=detail)


def _within(path, parent):
    """Return True when ``path`` is inside ``parent`` (case-insensitive)."""
    try:
        Path(path).resolve().relative_to(Path(parent).resolve())
        return True
    except (OSError, ValueError):
        return False


def _secret_key_check():
    key = (settings.SECRET_KEY or '').strip()
    if not key or key.lower() in PLACEHOLDER_SECRETS:
        return _check(
            'secret_key', 'Django SECRET_KEY', STATUS_ERROR,
            'Set a unique SECRET_KEY in the environment.',
        )
    if len(key) < 50:
        return _check(
            'secret_key', 'Django SECRET_KEY', STATUS_WARN,
            'SECRET_KEY is shorter than the 50-character Django default.',
        )
    return _check(
        'secret_key', 'Django SECRET_KEY', STATUS_OK, 'Configured.'
    )


def _debug_check():
    if settings.DEBUG:
        return _check(
            'debug', 'Debug mode', STATUS_ERROR,
            'DEBUG must be off in production (set DJANGO_ENV=production).',
        )
    return _check('debug', 'Debug mode', STATUS_OK, 'DEBUG is off.')


def _allowed_hosts_check():
    hosts = [
        host for host in settings.ALLOWED_HOSTS
        if host not in ('localhost', '127.0.0.1', '[::1]')
    ]
    if not hosts:
        return _check(
            'allowed_hosts', 'Allowed hosts', STATUS_WARN,
            'ALLOWED_HOSTS only contains localhost; add the production domain.',
        )
    return _check(
        'allowed_hosts', 'Allowed hosts', STATUS_OK,
        ', '.join(hosts),
    )


def _site_url_check():
    site_url = (settings.SITE_URL or '').strip()
    if not site_url:
        return _check(
            'site_url', 'Public site URL', STATUS_ERROR,
            'Set SITE_URL so payment and management emails link correctly.',
        )
    if not site_url.startswith('https://'):
        return _check(
            'site_url', 'Public site URL', STATUS_WARN,
            f'SITE_URL should use https:// (currently {site_url}).',
        )
    return _check(
        'site_url', 'Public site URL', STATUS_OK, site_url
    )


def _paystack_check():
    secret = (settings.PAYSTACK_SECRET_KEY or '').strip()
    public = (settings.PAYSTACK_PUBLIC_KEY or '').strip()
    if not secret or not public:
        return _check(
            'paystack', 'Paystack keys', STATUS_ERROR,
            'Set PAYSTACK_SECRET_KEY and PAYSTACK_PUBLIC_KEY.',
        )
    if secret.startswith('sk_test') or public.startswith('pk_test'):
        return _check(
            'paystack', 'Paystack keys', STATUS_WARN,
            'Test keys are configured; switch to live keys before go-live.',
        )
    return _check(
        'paystack', 'Paystack keys', STATUS_OK, 'Live keys configured.'
    )


def _webhook_check():
    webhook = (settings.PAYSTACK_WEBHOOK_URL or '').strip()
    if not webhook:
        return _check(
            'paystack_webhook', 'Paystack webhook', STATUS_WARN,
            'PAYSTACK_WEBHOOK_URL is blank; set the webhook in the Paystack '
            'dashboard to /payments/webhook/paystack/.',
        )
    if not webhook.startswith('https://'):
        return _check(
            'paystack_webhook', 'Paystack webhook', STATUS_ERROR,
            'The Paystack webhook URL must use https://.',
        )
    if '/payments/webhook/paystack' not in webhook:
        return _check(
            'paystack_webhook', 'Paystack webhook', STATUS_WARN,
            'Webhook URL does not point at /payments/webhook/paystack/.',
        )
    return _check(
        'paystack_webhook', 'Paystack webhook', STATUS_OK, webhook
    )


def _email_check():
    backend = (settings.EMAIL_BACKEND or '')
    if 'console' in backend or 'locmem' in backend:
        return _check(
            'email', 'Outbound email', STATUS_ERROR,
            'EMAIL_BACKEND is a test/console backend; customers will not '
            'receive confirmations or reminders.',
        )
    if not settings.EMAIL_HOST_USER or not settings.EMAIL_HOST_PASSWORD:
        return _check(
            'email', 'Outbound email', STATUS_ERROR,
            'Set EMAIL_HOST_USER and EMAIL_HOST_PASSWORD (Gmail app password).',
        )
    if not settings.EMAIL_USE_TLS:
        return _check(
            'email', 'Outbound email', STATUS_WARN,
            'EMAIL_USE_TLS is off; Gmail SMTP normally requires TLS on 587.',
        )
    return _check(
        'email', 'Outbound email', STATUS_OK,
        f'{settings.EMAIL_HOST}:{settings.EMAIL_PORT} as '
        f'{settings.EMAIL_HOST_USER}',
    )


def _bank_details_check():
    missing = [
        name for name in (
            'COMPANY_BANK_NAME',
            'COMPANY_BANK_ACCOUNT_NAME',
            'COMPANY_BANK_ACCOUNT_NUMBER',
        )
        if not getattr(settings, name, '')
    ]
    if missing:
        return _check(
            'bank_details', 'Bank transfer details', STATUS_ERROR,
            'Missing ' + ', '.join(missing) + '. Add the real account details '
            'before enabling bank transfers.',
        )
    return _check(
        'bank_details', 'Bank transfer details', STATUS_OK,
        f'{settings.COMPANY_BANK_NAME} / '
        f'{settings.COMPANY_BANK_ACCOUNT_NUMBER}',
    )


def _private_media_check():
    private = Path(settings.PRIVATE_MEDIA_ROOT)
    media = Path(settings.MEDIA_ROOT)
    if _within(private, media):
        return _check(
            'private_media', 'Private proof storage', STATUS_ERROR,
            'PRIVATE_MEDIA_ROOT must be outside MEDIA_ROOT so payment proofs '
            'are never publicly served.',
        )
    if private.exists():
        if not os.access(private, os.W_OK):
            return _check(
                'private_media', 'Private proof storage', STATUS_ERROR,
                f'{private} is not writable by the application user.',
            )
        return _check(
            'private_media', 'Private proof storage', STATUS_OK,
            str(private),
        )
    # Walk up to the nearest existing ancestor; the storage backend creates
    # missing directories on the first upload.
    ancestor = private.parent
    while not ancestor.exists() and ancestor != ancestor.parent:
        ancestor = ancestor.parent
    if ancestor.exists() and os.access(ancestor, os.W_OK):
        return _check(
            'private_media', 'Private proof storage', STATUS_WARN,
            f'{private} does not exist yet; it will be created on the first '
            f'proof upload because {ancestor} is writable.',
        )
    return _check(
        'private_media', 'Private proof storage', STATUS_ERROR,
        f'{private} does not exist and no writable parent directory was '
        'found.',
    )


def _booking_policy_check():
    deposit = settings.BOOKING_DEPOSIT_PERCENT
    paystack_hold = settings.BOOKING_PAYSTACK_HOLD_MINUTES
    bank_hold = settings.BOOKING_BANK_TRANSFER_HOLD_HOURS
    cancellation = settings.BOOKING_CANCELLATION_HOURS
    reminder = settings.BOOKING_REMINDER_HOURS

    problems = []
    if not 1 <= deposit <= 100:
        problems.append('BOOKING_DEPOSIT_PERCENT must be 1-100')
    if paystack_hold <= 0:
        problems.append('BOOKING_PAYSTACK_HOLD_MINUTES must be positive')
    if bank_hold <= 0:
        problems.append('BOOKING_BANK_TRANSFER_HOLD_HOURS must be positive')
    if cancellation < 0:
        problems.append('BOOKING_CANCELLATION_HOURS cannot be negative')
    if reminder <= 0:
        problems.append('BOOKING_REMINDER_HOURS must be positive')

    if problems:
        return _check(
            'booking_policy', 'Booking policy settings', STATUS_ERROR,
            '; '.join(problems) + '.',
        )
    return _check(
        'booking_policy', 'Booking policy settings', STATUS_OK,
        f'deposit {deposit}%, card hold {paystack_hold}m, bank hold '
        f'{bank_hold}h, change window {cancellation}h, reminder '
        f'{reminder}h.',
    )


def _static_files_check():
    static_root = Path(settings.STATIC_ROOT)
    if not static_root.exists():
        return _check(
            'static_files', 'Collected static files', STATUS_WARN,
            f'{static_root} does not exist; run collectstatic before reload.',
        )
    return _check(
        'static_files', 'Collected static files', STATUS_OK,
        str(static_root),
    )


def pending_migrations():
    """Return pending migration objects, or ``None`` if the DB is unreachable."""
    try:
        executor = MigrationExecutor(connection)
        targets = executor.loader.graph.leaf_nodes()
        return executor.migration_plan(targets)
    except Exception:
        return None


def _migrations_check():
    plan = pending_migrations()
    if plan is None:
        return _check(
            'migrations', 'Database migrations', STATUS_WARN,
            'Could not inspect the database; run migrate manually if needed.',
        )
    if plan:
        names = ', '.join(
            f'{migration.app_label}.{migration.name}'
            for migration, _backwards in plan[:5]
        )
        more = '' if len(plan) <= 5 else f' (+{len(plan) - 5} more)'
        return _check(
            'migrations', 'Database migrations', STATUS_ERROR,
            f'{len(plan)} migration(s) pending: {names}{more}. Run migrate '
            'before reloading the app.',
        )
    return _check(
        'migrations', 'Database migrations', STATUS_OK,
        'No pending migrations.',
    )


def _manual_checks():
    return [
        _check(
            'scheduled_tasks', 'Scheduled tasks', STATUS_MANUAL,
            'On PythonAnywhere, schedule send_booking_reminders and '
            'release_expired_slot_holds to run hourly.',
        ),
        _check(
            'webhook_dashboard', 'Paystack dashboard', STATUS_MANUAL,
            'Confirm the live webhook URL and that the account is in live '
            'mode before taking real payments.',
        ),
        _check(
            'backups', 'Backups', STATUS_MANUAL,
            'Back up the database and PRIVATE_MEDIA_ROOT before the deploy.',
        ),
    ]


def run_readiness_checks(include_migrations=True):
    """Return every readiness check in display order."""
    checks = [
        _secret_key_check(),
        _debug_check(),
        _allowed_hosts_check(),
        _site_url_check(),
        _paystack_check(),
        _webhook_check(),
        _email_check(),
        _bank_details_check(),
        _private_media_check(),
        _booking_policy_check(),
        _static_files_check(),
    ]
    if include_migrations:
        checks.append(_migrations_check())
    checks.extend(_manual_checks())
    return checks


def blocking_checks(checks):
    return [check for check in checks if check.is_blocking]
