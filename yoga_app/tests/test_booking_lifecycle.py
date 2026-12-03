"""Tests for Slice 5: reminders, calendar invites, cancellation and reschedule."""
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

import pytest
from django.core import mail
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from yoga_app.models import Booking, Consultant, ConsultantSlot, Payment
from yoga_app.services.booking_service import (
    BookingChangeNotAllowed, BookingService, SlotUnavailable,
)
from yoga_app.services.payment_service import PaymentService
from yoga_app.tasks import (
    send_booking_cancellation_email,
    send_booking_confirmation_email,
    send_booking_reminder_email,
    send_booking_reschedule_email,
)
from yoga_app.utils.calendar import booking_ics_filename, build_booking_ics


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
    """Confirm a booking and place its session comfortably in the future."""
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


def _schedule_in(slot, hours):
    slot.start = timezone.now() + timedelta(hours=hours)
    slot.save(update_fields=['start', 'updated_at'])


def _new_slot(consultant, hours=72, price='25000.00'):
    return ConsultantSlot.objects.create(
        consultant=consultant,
        start=timezone.now() + timedelta(hours=hours),
        duration_minutes=60,
        price=Decimal(price),
    )


@pytest.fixture
def email_settings(settings):
    settings.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
    settings.SITE_URL = 'https://example.com'
    settings.RATELIMIT_ENABLE = False
    mail.outbox.clear()
    yield settings
    mail.outbox.clear()


# ── Calendar invites ──────────────────────────────────────────────────────────

@pytest.mark.service
class TestCalendarInvite:
    def test_builds_publish_invite(self, consultant_slot):
        booking = _create_booking(consultant_slot)

        ics = build_booking_ics(
            booking, manage_url='https://example.com/manage/token/'
        )

        assert ics.startswith('BEGIN:VCALENDAR\r\n')
        assert ics.endswith('\r\n')
        assert 'VERSION:2.0' in ics
        assert 'METHOD:PUBLISH' in ics
        assert 'STATUS:CONFIRMED' in ics
        assert f'UID:booking-{booking.id}@yogakailasa.com' in ics
        assert 'DTSTART:' in ics
        assert 'DTEND:' in ics
        assert 'Test Consultant' in ics
        assert 'https://example.com/manage/token/' in ics
        assert 'BEGIN:VEVENT' in ics and 'END:VEVENT' in ics

    def test_cancel_invite_is_marked_cancelled(self, consultant_slot):
        booking = _create_booking(consultant_slot)

        ics = build_booking_ics(
            booking, method='CANCEL', status='CANCELLED', sequence=2
        )

        assert 'METHOD:CANCEL' in ics
        assert 'STATUS:CANCELLED' in ics
        assert 'SEQUENCE:2' in ics

    def test_lines_are_folded_to_75_octets(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        ics = build_booking_ics(
            booking,
            manage_url='https://example.com/manage/' + 'a' * 200,
        )

        for line in ics.split('\r\n'):
            assert len(line.encode('utf-8')) <= 75

    def test_special_characters_are_escaped(self, consultant):
        consultant.name = 'A, B; C'
        consultant.save(update_fields=['name'])
        slot = ConsultantSlot.objects.create(
            consultant=consultant,
            start=timezone.now() + timedelta(days=2),
            duration_minutes=60,
            price=Decimal('25000.00'),
        )
        booking = _create_booking(slot)

        ics = build_booking_ics(booking, manage_url='https://example.com/')

        assert 'A\\, B\\; C' in ics

    def test_filename_is_stable(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        assert booking_ics_filename(booking) == (
            f'yoga-kailaasa-booking-{booking.id}.ics'
        )


# ── Reminder window and idempotency ───────────────────────────────────────────

@pytest.mark.service
class TestReminderWindow:
    def test_confirmed_booking_inside_window(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        _schedule_in(consultant_slot, 12)

        candidates = BookingService.reminder_candidates()

        assert booking in candidates

    def test_booking_outside_window_is_excluded(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        _schedule_in(consultant_slot, 30)

        assert booking not in BookingService.reminder_candidates()

    def test_unconfirmed_booking_is_excluded(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        _schedule_in(consultant_slot, 12)

        assert booking not in BookingService.reminder_candidates()

    def test_already_reminded_booking_is_excluded(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        _schedule_in(consultant_slot, 12)
        booking.reminder_sent_at = timezone.now()
        booking.save(update_fields=['reminder_sent_at'])

        assert booking not in BookingService.reminder_candidates()

    def test_cancelled_booking_is_excluded(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        _schedule_in(consultant_slot, 12)
        booking.status = 'cancelled'
        booking.save(update_fields=['status'])

        assert booking not in BookingService.reminder_candidates()

    def test_mark_reminder_sent_is_idempotent(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        _confirm(booking)

        assert BookingService.mark_reminder_sent(booking) is True
        assert BookingService.mark_reminder_sent(booking) is False

        booking.refresh_from_db()
        assert booking.reminder_sent_at is not None


# ── Reminder email + command ──────────────────────────────────────────────────

@pytest.mark.service
class TestReminderEmailAndCommand:
    def test_task_sends_once_with_calendar_attachment(
        self, consultant_slot, email_settings
    ):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        _schedule_in(consultant_slot, 12)

        assert send_booking_reminder_email(booking.id) is True
        assert len(mail.outbox) == 1
        message = mail.outbox[0]
        assert 'Reminder' in message.subject
        assert any(
            name.endswith('.ics') for name, _, _ in message.attachments
        )

        booking.refresh_from_db()
        assert booking.reminder_sent_at is not None

        assert send_booking_reminder_email(booking.id) is False
        assert len(mail.outbox) == 1

    def test_task_skips_unconfirmed_booking(
        self, consultant_slot, email_settings
    ):
        booking = _create_booking(consultant_slot)
        _schedule_in(consultant_slot, 12)

        assert send_booking_reminder_email(booking.id) is False
        assert len(mail.outbox) == 0

    def test_command_dry_run_sends_nothing(
        self, consultant_slot, email_settings
    ):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        _schedule_in(consultant_slot, 12)

        out = StringIO()
        call_command('send_booking_reminders', '--dry-run', stdout=out)

        assert 'Would send 1' in out.getvalue()
        assert len(mail.outbox) == 0
        booking.refresh_from_db()
        assert booking.reminder_sent_at is None

    def test_command_sends_and_marks(
        self, consultant_slot, email_settings
    ):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        _schedule_in(consultant_slot, 12)

        out = StringIO()
        call_command('send_booking_reminders', stdout=out)

        assert 'Sent 1 reminder(s)' in out.getvalue()
        assert len(mail.outbox) == 1
        booking.refresh_from_db()
        assert booking.reminder_sent_at is not None


# ── Cancellation ──────────────────────────────────────────────────────────────

@pytest.mark.service
class TestCancelBooking:
    def test_cancels_and_releases_slot(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        Payment.objects.create(
            booking=booking,
            amount=Decimal('100.00'),
            reference='open-transfer-1',
            purpose='booking',
            method='bank_transfer',
            status='pending',
        )

        BookingService.cancel_booking(booking, reason='Travel')

        booking.refresh_from_db()
        consultant_slot.refresh_from_db()
        assert booking.status == 'cancelled'
        assert consultant_slot.status == ConsultantSlot.STATUS_OPEN
        assert consultant_slot.held_until is None
        payment = Payment.objects.get(reference='open-transfer-1')
        assert payment.status == 'failed'
        assert 'Travel' in payment.admin_note

    def test_customer_cannot_cancel_inside_window(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        _schedule_in(consultant_slot, 2)

        with pytest.raises(BookingChangeNotAllowed):
            BookingService.cancel_booking(booking)

        booking.refresh_from_db()
        assert booking.status == 'confirmed'

    def test_completed_booking_cannot_be_cancelled(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        booking.status = 'completed'
        booking.save(update_fields=['status'])

        with pytest.raises(BookingChangeNotAllowed):
            BookingService.cancel_booking(booking)

    def test_staff_can_cancel_without_window(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        _schedule_in(consultant_slot, 1)

        BookingService.cancel_booking(booking, by_customer=False)

        booking.refresh_from_db()
        assert booking.status == 'cancelled'

    def test_cancel_is_idempotent(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        _confirm(booking)

        BookingService.cancel_booking(booking)
        BookingService.cancel_booking(booking)

        booking.refresh_from_db()
        assert booking.status == 'cancelled'


# ── Rescheduling ──────────────────────────────────────────────────────────────

@pytest.mark.service
class TestRescheduleBooking:
    def test_confirmed_booking_moves_to_new_slot(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        new_slot = _new_slot(consultant_slot.consultant)

        BookingService.reschedule_booking(booking, new_slot.id)

        booking.refresh_from_db()
        consultant_slot.refresh_from_db()
        new_slot.refresh_from_db()
        assert booking.slot_id == new_slot.id
        assert booking.status == 'confirmed'
        assert booking.preferred_date == timezone.localtime(
            new_slot.start
        ).date()
        assert new_slot.status == ConsultantSlot.STATUS_BOOKED
        assert new_slot.held_until is None
        assert consultant_slot.status == ConsultantSlot.STATUS_OPEN
        assert consultant_slot.held_until is None

    def test_pending_booking_holds_new_slot(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        _schedule_in(consultant_slot, 48)
        new_slot = _new_slot(consultant_slot.consultant)

        BookingService.reschedule_booking(booking, new_slot.id)

        booking.refresh_from_db()
        new_slot.refresh_from_db()
        consultant_slot.refresh_from_db()
        assert booking.status == 'pending_payment'
        assert booking.slot_id == new_slot.id
        assert new_slot.status == ConsultantSlot.STATUS_HELD
        assert new_slot.held_until > timezone.now() + timedelta(hours=23)
        assert consultant_slot.status == ConsultantSlot.STATUS_OPEN

    def test_reschedule_resets_reminder(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        booking.reminder_sent_at = timezone.now()
        booking.save(update_fields=['reminder_sent_at'])
        new_slot = _new_slot(consultant_slot.consultant)

        BookingService.reschedule_booking(booking, new_slot.id)

        booking.refresh_from_db()
        assert booking.reminder_sent_at is None

    def test_customer_cannot_reschedule_inside_window(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        _schedule_in(consultant_slot, 2)
        new_slot = _new_slot(consultant_slot.consultant)

        with pytest.raises(BookingChangeNotAllowed):
            BookingService.reschedule_booking(booking, new_slot.id)

        booking.refresh_from_db()
        assert booking.slot_id == consultant_slot.id

    def test_same_slot_is_rejected(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        _confirm(booking)

        with pytest.raises(BookingChangeNotAllowed):
            BookingService.reschedule_booking(
                booking, consultant_slot.id
            )

    def test_other_consultants_slot_is_rejected(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        other = Consultant.objects.create(
            name='Other Consultant', specialty='Breathwork'
        )
        other_slot = _new_slot(other)

        with pytest.raises(SlotUnavailable):
            BookingService.reschedule_booking(booking, other_slot.id)

    def test_unavailable_slot_is_rejected(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        new_slot = _new_slot(consultant_slot.consultant)
        new_slot.status = ConsultantSlot.STATUS_HELD
        new_slot.save(update_fields=['status'])

        with pytest.raises(SlotUnavailable):
            BookingService.reschedule_booking(booking, new_slot.id)


# ── Management views ──────────────────────────────────────────────────────────

@pytest.mark.view
class TestBookingManageViews:
    @pytest.fixture(autouse=True)
    def _env(self, email_settings):
        pass

    def test_invalid_token_redirects(self, client):
        response = client.get(reverse('booking_manage', args=['bad-token']))

        assert response.status_code == 302
        assert response['Location'] == reverse('booking')

    def test_get_shows_booking_and_slots(self, client, consultant_slot):
        booking = _create_booking(consultant_slot)
        _schedule_in(consultant_slot, 48)
        token = BookingService.manage_token(booking)
        _new_slot(consultant_slot.consultant)

        response = client.get(reverse('booking_manage', args=[token]))

        assert response.status_code == 200
        assert response.context['can_change'] is True
        assert booking.full_name.encode() in response.content
        assert response.context['slots'].count() == 1

    def test_cancel_post_cancels_and_emails(
        self, client, consultant_slot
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
                {'action': 'cancel', 'reason': 'Travel'},
            )

        assert response.status_code == 302
        booking.refresh_from_db()
        assert booking.status == 'cancelled'
        send.assert_called_once_with(booking.id, 'Travel')

    def test_reschedule_post_moves_booking(
        self, client, consultant_slot
    ):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        token = BookingService.manage_token(booking)
        new_slot = _new_slot(consultant_slot.consultant)

        with patch(
            'yoga_app.views.booking_views.'
            'send_booking_reschedule_email.delay'
        ) as send:
            response = client.post(
                reverse('booking_manage', args=[token]),
                {'action': 'reschedule', 'slot': new_slot.id},
            )

        assert response.status_code == 302
        booking.refresh_from_db()
        assert booking.slot_id == new_slot.id
        send.assert_called_once_with(booking.id)

    def test_manage_page_blocks_changes_inside_window(
        self, client, consultant_slot
    ):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        _schedule_in(consultant_slot, 2)
        token = BookingService.manage_token(booking)

        response = client.get(reverse('booking_manage', args=[token]))

        assert response.status_code == 200
        assert response.context['can_change'] is False
        assert b'Changes are closed' in response.content

    def test_ics_download(self, client, consultant_slot):
        booking = _create_booking(consultant_slot)
        token = BookingService.manage_token(booking)

        response = client.get(reverse('booking_ics', args=[token]))

        assert response.status_code == 200
        assert response['Content-Type'].startswith('text/calendar')
        assert 'attachment; filename=' in response['Content-Disposition']
        assert b'BEGIN:VCALENDAR' in response.content
        assert b'METHOD:PUBLISH' in response.content

    def test_ics_for_cancelled_booking_is_cancelled(
        self, client, consultant_slot
    ):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        BookingService.cancel_booking(booking)
        token = BookingService.manage_token(booking)

        response = client.get(reverse('booking_ics', args=[token]))

        assert b'METHOD:CANCEL' in response.content
        assert b'STATUS:CANCELLED' in response.content

    def test_ics_without_slot_returns_404(self, client):
        booking = Booking.objects.create(
            full_name='Free Form',
            email='free@example.com',
            preferred_date='2026-12-20',
            preferred_time='Morning (8am-12pm)',
        )
        token = BookingService.manage_token(booking)

        response = client.get(reverse('booking_ics', args=[token]))

        assert response.status_code == 404


# ── Lifecycle emails ──────────────────────────────────────────────────────────

@pytest.mark.view
class TestStaffLifecycleEmails:
    @pytest.fixture(autouse=True)
    def _env(self, email_settings):
        pass

    def test_staff_cancel_notifies_and_closes_open_payments(
        self, client, admin_user, consultant_slot
    ):
        booking = _create_booking(consultant_slot)
        payment = Payment.objects.create(
            booking=booking,
            amount=Decimal('100.00'),
            reference='staff-cancel-1',
            purpose='booking',
            method='bank_transfer',
            status='awaiting_verification',
        )
        client.force_login(admin_user)

        with patch(
            'yoga_app.views.teacher_views.'
            'send_booking_cancellation_email.delay'
        ) as send:
            response = client.post(
                reverse(
                    'teacher_update_booking_status', args=[booking.id]
                ),
                {'status': 'cancelled'},
            )

        assert response.status_code == 200
        booking.refresh_from_db()
        payment.refresh_from_db()
        assert booking.status == 'cancelled'
        assert payment.status == 'failed'
        send.assert_called_once_with(booking.id, 'Cancelled by staff')

    def test_staff_confirm_sends_confirmation(
        self, client, admin_user, consultant_slot
    ):
        booking = _create_booking(consultant_slot)
        client.force_login(admin_user)

        with patch(
            'yoga_app.views.teacher_views.'
            'send_booking_confirmation_email.delay'
        ) as send:
            response = client.post(
                reverse('teacher_update_booking_status', args=[booking.id]),
                {'status': 'confirmed'},
            )

        assert response.status_code == 200
        booking.refresh_from_db()
        assert booking.status == 'confirmed'
        send.assert_called_once_with(booking.id)


@pytest.mark.service
class TestLifecycleEmails:
    def test_confirmation_email_attaches_calendar(
        self, consultant_slot, email_settings
    ):
        booking = _create_booking(consultant_slot)
        _confirm(booking)

        assert send_booking_confirmation_email(booking.id) is True

        assert len(mail.outbox) == 1
        message = mail.outbox[0]
        assert 'Booking Confirmed' in message.subject
        assert any(
            name.endswith('.ics') for name, _, _ in message.attachments
        )
        body = message.alternatives[0][0]
        assert 'booking management page' in body

    def test_cancellation_email_attaches_cancel_event(
        self, consultant_slot, email_settings
    ):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        BookingService.cancel_booking(booking, reason='Travel')

        assert send_booking_cancellation_email(
            booking.id, 'Travel'
        ) is True

        assert len(mail.outbox) == 1
        message = mail.outbox[0]
        assert 'Cancelled' in message.subject
        attachment = message.attachments[0]
        assert attachment[0].endswith('.ics')
        assert 'METHOD:CANCEL' in str(attachment[1])

    def test_reschedule_email_attaches_updated_event(
        self, consultant_slot, email_settings
    ):
        booking = _create_booking(consultant_slot)
        _confirm(booking)
        new_slot = _new_slot(consultant_slot.consultant)
        BookingService.reschedule_booking(booking, new_slot.id)

        assert send_booking_reschedule_email(booking.id) is True

        assert len(mail.outbox) == 1
        message = mail.outbox[0]
        assert 'moved' in message.subject
        attachment = message.attachments[0]
        assert attachment[0].endswith('.ics')
        assert 'SEQUENCE:1' in str(attachment[1])

    def test_payment_fulfilment_sends_confirmation(
        self, consultant_slot, email_settings
    ):
        booking = _create_booking(consultant_slot)
        payment = Payment.objects.create(
            user=booking.user,
            booking=booking,
            amount=booking.deposit_amount,
            reference='booking-pay-1',
            purpose='booking',
            method='paystack',
            status='success',
            paid_at=timezone.now(),
        )

        PaymentService._fulfill_booking_payment(payment)

        booking.refresh_from_db()
        assert booking.status == 'confirmed'
        assert len(mail.outbox) == 1
