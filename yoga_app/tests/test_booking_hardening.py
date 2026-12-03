"""Tests for Slice 6: booking hardening and deployment readiness."""
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from yoga_app.models import ConsultantSlot, Payment
from yoga_app.services.booking_service import BookingService, SlotUnavailable
from yoga_app.services.readiness import (
    STATUS_ERROR,
    STATUS_WARN,
    blocking_checks,
    run_readiness_checks,
)


def _create_booking(slot, **overrides):
    data = {
        'slot_id': slot.id,
        'full_name': 'Ada Lovelace',
        'email': 'ada@example.com',
        'phone_number': '08012345678',
        'message': 'Looking forward to it.',
        'payment_option': 'deposit',
    }
    data.update(overrides)
    return BookingService.create_slot_booking(**data)


def _confirm(booking, hours=48):
    slot = booking.slot
    slot.start = timezone.now() + timedelta(hours=hours)
    slot.status = ConsultantSlot.STATUS_BOOKED
    slot.held_until = None
    slot.save(update_fields=['start', 'status', 'held_until', 'updated_at'])

    booking.status = 'confirmed'
    booking.payment_status = 'paid'
    booking.amount_paid = booking.total_amount
    booking.preferred_date = timezone.localtime(slot.start).date()
    booking.save(update_fields=[
        'status', 'payment_status', 'amount_paid', 'preferred_date',
        'updated_at',
    ])
    return booking


@pytest.fixture
def email_settings(settings):
    settings.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
    settings.SITE_URL = 'https://example.com'
    settings.RATELIMIT_ENABLE = False
    yield settings


@pytest.fixture
def ready_settings(settings, tmp_path):
    """Production-like settings with no blocking readiness issues."""
    settings.DEBUG = False
    settings.SECRET_KEY = 's' * 60
    settings.ALLOWED_HOSTS = ['yogakailasa.com', 'www.yogakailasa.com']
    settings.SITE_URL = 'https://yogakailasa.com'
    settings.PAYSTACK_SECRET_KEY = 'sk_live_example'
    settings.PAYSTACK_PUBLIC_KEY = 'pk_live_example'
    settings.PAYSTACK_WEBHOOK_URL = (
        'https://yogakailasa.com/payments/webhook/paystack/'
    )
    settings.EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
    settings.EMAIL_HOST_USER = 'notifications@yogakailasa.com'
    settings.EMAIL_HOST_PASSWORD = 'app-password'
    settings.EMAIL_USE_TLS = True
    settings.COMPANY_BANK_NAME = 'Example Bank'
    settings.COMPANY_BANK_ACCOUNT_NAME = 'Yoga Kailaasa'
    settings.COMPANY_BANK_ACCOUNT_NUMBER = '0123456789'
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / 'private_proofs')
    settings.MEDIA_ROOT = str(tmp_path / 'media')
    settings.BOOKING_DEPOSIT_PERCENT = 30
    settings.BOOKING_PAYSTACK_HOLD_MINUTES = 30
    settings.BOOKING_BANK_TRANSFER_HOLD_HOURS = 24
    settings.BOOKING_CANCELLATION_HOURS = 24
    settings.BOOKING_REMINDER_HOURS = 24
    yield settings


def _check(checks, key):
    return next(check for check in checks if check.key == key)


# ── Reschedule input validation ───────────────────────────────────────────────

@pytest.mark.service
class TestRescheduleInputValidation:
    def test_service_rejects_non_numeric_slot_id(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        _confirm(booking)

        with pytest.raises(SlotUnavailable):
            BookingService.reschedule_booking(booking, 'not-a-slot')

        booking.refresh_from_db()
        assert booking.slot_id == consultant_slot.id

    def test_view_does_not_500_on_non_numeric_slot_id(
        self, client, consultant_slot, email_settings
    ):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        token = BookingService.manage_token(booking)

        response = client.post(
            reverse('booking_manage', args=[token]),
            {'action': 'reschedule', 'slot': 'not-a-slot'},
        )

        assert response.status_code == 302
        booking.refresh_from_db()
        assert booking.slot_id == consultant_slot.id


# ── Cancellation reason cap ───────────────────────────────────────────────────

@pytest.mark.service
class TestCancellationReasonCap:
    def test_service_caps_reason_in_payment_note(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        payment = Payment.objects.create(
            booking=booking,
            amount=Decimal('100.00'),
            reference='cap-reason-1',
            purpose='booking',
            method='bank_transfer',
            status='pending',
        )

        BookingService.cancel_booking(booking, reason='z' * 900)

        payment.refresh_from_db()
        assert 'z' * 500 in payment.admin_note
        assert 'z' * 501 not in payment.admin_note

    def test_view_caps_reason_before_email(
        self, client, consultant_slot, email_settings
    ):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        token = BookingService.manage_token(booking)

        with patch(
            'yoga_app.views.booking_views.'
            'send_booking_cancellation_email.delay'
        ) as send:
            response = client.post(
                reverse('booking_manage', args=[token]),
                {'action': 'cancel', 'reason': 'x' * 1200},
            )

        assert response.status_code == 302
        sent_reason = send.call_args[0][1]
        assert len(sent_reason) == BookingService.MAX_CANCELLATION_REASON_LENGTH


# ── Private response headers ──────────────────────────────────────────────────

@pytest.mark.view
class TestPrivateResponseHeaders:
    @pytest.fixture(autouse=True)
    def _env(self, email_settings):
        pass

    def test_manage_page_is_not_cacheable(self, client, consultant_slot):
        booking = _create_booking(consultant_slot)
        token = BookingService.manage_token(booking)

        response = client.get(reverse('booking_manage', args=[token]))

        assert response['Cache-Control'] == 'private, no-store'
        assert response['Referrer-Policy'] == 'no-referrer'
        assert response['X-Robots-Tag'] == 'noindex, nofollow'

    def test_manage_redirect_is_not_cacheable(self, client):
        response = client.get(reverse('booking_manage', args=['bad-token']))

        assert response.status_code == 302
        assert response['Cache-Control'] == 'private, no-store'
        assert response['Referrer-Policy'] == 'no-referrer'

    def test_ics_download_is_not_cacheable(self, client, consultant_slot):
        booking = _create_booking(consultant_slot)
        token = BookingService.manage_token(booking)

        response = client.get(reverse('booking_ics', args=[token]))

        assert response.status_code == 200
        assert response['Cache-Control'] == 'private, no-store'
        assert response['Referrer-Policy'] == 'no-referrer'
        assert response['X-Robots-Tag'] == 'noindex, nofollow'

    def test_ics_endpoint_is_rate_limited(self, client, consultant_slot, settings):
        settings.RATELIMIT_ENABLE = True
        cache.clear()
        booking = _create_booking(consultant_slot)
        token = BookingService.manage_token(booking)
        url = reverse('booking_ics', args=[token])

        responses = [client.get(url) for _ in range(31)]

        assert responses[0].status_code == 200
        assert responses[-1].status_code == 403
        cache.clear()


# ── Readiness checks ──────────────────────────────────────────────────────────

@pytest.mark.service
class TestBookingReadiness:
    def test_ready_configuration_has_no_blocking_issues(self, ready_settings):
        checks = run_readiness_checks(include_migrations=False)

        assert blocking_checks(checks) == []
        assert _check(checks, 'secret_key').status == 'ok'
        assert _check(checks, 'paystack').status == 'ok'
        assert _check(checks, 'bank_details').status == 'ok'

    def test_debug_and_missing_bank_details_are_blocking(self, ready_settings):
        ready_settings.DEBUG = True
        ready_settings.COMPANY_BANK_NAME = ''

        checks = run_readiness_checks(include_migrations=False)
        blocking = {check.key for check in blocking_checks(checks)}

        assert {'debug', 'bank_details'} <= blocking

    def test_test_paystack_keys_are_a_warning(self, ready_settings):
        ready_settings.PAYSTACK_SECRET_KEY = 'sk_test_example'
        ready_settings.PAYSTACK_PUBLIC_KEY = 'pk_test_example'

        checks = run_readiness_checks(include_migrations=False)

        assert _check(checks, 'paystack').status == STATUS_WARN

    def test_private_media_inside_media_root_is_blocking(
        self, ready_settings, tmp_path
    ):
        ready_settings.MEDIA_ROOT = str(tmp_path / 'media')
        ready_settings.PRIVATE_MEDIA_ROOT = str(
            tmp_path / 'media' / 'payment_proofs'
        )

        checks = run_readiness_checks(include_migrations=False)

        assert _check(checks, 'private_media').status == STATUS_ERROR

    def test_console_email_backend_is_blocking(self, ready_settings):
        ready_settings.EMAIL_BACKEND = (
            'django.core.mail.backends.console.EmailBackend'
        )

        checks = run_readiness_checks(include_migrations=False)

        assert _check(checks, 'email').status == STATUS_ERROR

    def test_command_reports_success(self, ready_settings):
        out = StringIO()
        call_command('booking_readiness', '--skip-db', stdout=out)

        assert 'readiness checks passed' in out.getvalue()

    def test_strict_command_exits_on_blocking_issue(self, ready_settings):
        ready_settings.COMPANY_BANK_ACCOUNT_NUMBER = ''

        with pytest.raises(SystemExit):
            call_command(
                'booking_readiness', '--skip-db', '--strict',
                stdout=StringIO(),
            )
