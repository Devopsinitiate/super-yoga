"""Tests for Slice 2: slot selection, holds and the release command."""
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from yoga_app.forms import SlotBookingForm
from yoga_app.models import Booking, Consultant, ConsultantSlot
from yoga_app.services.booking_service import BookingService, SlotUnavailable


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


def _expire_slot(slot):
    slot.refresh_from_db()
    slot.held_until = timezone.now() - timedelta(minutes=1)
    slot.save(update_fields=['held_until'])
    return slot


@pytest.mark.service
class TestBookingService:
    def test_open_slots_only_returns_bookable(self, consultant, consultant_slot):
        past = ConsultantSlot.objects.create(
            consultant=consultant,
            start=timezone.now() - timedelta(days=1),
        )
        inactive = ConsultantSlot.objects.create(
            consultant=consultant,
            start=timezone.now() + timedelta(days=2),
            is_active=False,
        )
        held = ConsultantSlot.objects.create(
            consultant=consultant,
            start=timezone.now() + timedelta(days=3),
            status=ConsultantSlot.STATUS_HELD,
        )

        slots = list(BookingService.open_slots())

        assert consultant_slot in slots
        assert past not in slots
        assert inactive not in slots
        assert held not in slots

    def test_open_slots_filtered_by_consultant(
        self, consultant, consultant_slot
    ):
        other = Consultant.objects.create(
            name='Other Guide', specialty='Ayurveda', bio='Other'
        )
        other_slot = ConsultantSlot.objects.create(
            consultant=other,
            start=timezone.now() + timedelta(days=2),
        )

        slots = list(BookingService.open_slots(consultant))

        assert slots == [consultant_slot]
        assert other_slot not in slots

    def test_deposit_for_default_percentage(self, consultant_slot):
        assert BookingService.deposit_for(Decimal('25000.00')) == Decimal(
            '7500.00'
        )

    def test_deposit_for_custom_percentage(self, consultant_slot, settings):
        settings.BOOKING_DEPOSIT_PERCENT = 50
        assert BookingService.deposit_for(Decimal('25000.00')) == Decimal(
            '12500.00'
        )

    def test_deposit_for_zero_total(self):
        assert BookingService.deposit_for(Decimal('0.00')) == Decimal('0.00')

    def test_create_slot_booking_claims_slot(self, consultant_slot, user):
        booking = _create_booking(consultant_slot, user=user)

        consultant_slot.refresh_from_db()

        assert consultant_slot.status == ConsultantSlot.STATUS_HELD
        assert consultant_slot.held_until > timezone.now()
        assert booking.slot == consultant_slot
        assert booking.consultant == consultant_slot.consultant
        assert booking.user == user
        assert booking.status == 'pending_payment'
        assert booking.payment_option == 'deposit'
        assert booking.payment_status == 'unpaid'
        assert booking.total_amount == Decimal('25000.00')
        assert booking.deposit_amount == Decimal('7500.00')
        assert booking.amount_paid == Decimal('0.00')
        assert booking.preferred_date == timezone.localtime(
            consultant_slot.start
        ).date()
        assert booking.preferred_time in dict(Booking.TIME_CHOICES)

    def test_create_slot_booking_rejects_taken_slot(self, consultant_slot):
        _create_booking(consultant_slot)

        with pytest.raises(SlotUnavailable):
            _create_booking(consultant_slot)

        assert Booking.objects.filter(slot=consultant_slot).count() == 1

    def test_create_slot_booking_rejects_past_slot(self, consultant):
        slot = ConsultantSlot.objects.create(
            consultant=consultant,
            start=timezone.now() - timedelta(hours=1),
        )

        with pytest.raises(SlotUnavailable):
            _create_booking(slot)

        slot.refresh_from_db()
        assert slot.status == ConsultantSlot.STATUS_OPEN

    def test_create_slot_booking_rejects_invalid_payment_option(
        self, consultant_slot
    ):
        with pytest.raises(ValueError):
            _create_booking(consultant_slot, payment_option='installments')

    def test_release_expired_holds_cancels_and_reopens(
        self, consultant_slot
    ):
        booking = _create_booking(consultant_slot)
        _expire_slot(consultant_slot)

        result = BookingService.release_expired_holds()

        consultant_slot.refresh_from_db()
        booking.refresh_from_db()
        assert result == {'slots_released': 1, 'bookings_cancelled': 1}
        assert consultant_slot.status == ConsultantSlot.STATUS_OPEN
        assert consultant_slot.held_until is None
        assert booking.status == 'cancelled'

    def test_release_expired_holds_keeps_confirmed_bookings(
        self, consultant_slot
    ):
        booking = _create_booking(consultant_slot)
        booking.status = 'confirmed'
        booking.save(update_fields=['status'])
        _expire_slot(consultant_slot)

        result = BookingService.release_expired_holds()

        consultant_slot.refresh_from_db()
        booking.refresh_from_db()
        assert result == {'slots_released': 0, 'bookings_cancelled': 0}
        assert consultant_slot.status == ConsultantSlot.STATUS_BOOKED
        assert consultant_slot.held_until is None
        assert booking.status == 'confirmed'

    def test_release_expired_holds_ignores_future_holds(
        self, consultant_slot
    ):
        _create_booking(consultant_slot)

        result = BookingService.release_expired_holds()

        assert result == {'slots_released': 0, 'bookings_cancelled': 0}

    def test_release_expired_holds_dry_run_changes_nothing(
        self, consultant_slot
    ):
        booking = _create_booking(consultant_slot)
        _expire_slot(consultant_slot)

        result = BookingService.release_expired_holds(dry_run=True)

        consultant_slot.refresh_from_db()
        booking.refresh_from_db()
        assert result == {'slots_released': 1, 'bookings_cancelled': 1}
        assert consultant_slot.status == ConsultantSlot.STATUS_HELD
        assert booking.status == 'pending_payment'

    def test_release_slot_for_booking(self, consultant_slot):
        booking = _create_booking(consultant_slot)

        assert BookingService.release_slot_for_booking(booking) is True

        consultant_slot.refresh_from_db()
        assert consultant_slot.status == ConsultantSlot.STATUS_OPEN
        assert consultant_slot.held_until is None

    def test_mark_slot_booked(self, consultant_slot):
        booking = _create_booking(consultant_slot)

        assert BookingService.mark_slot_booked(booking) is True

        consultant_slot.refresh_from_db()
        assert consultant_slot.status == ConsultantSlot.STATUS_BOOKED
        assert consultant_slot.held_until is None


@pytest.mark.service
class TestReleaseExpiredHoldsCommand:
    def test_command_releases_expired_hold(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        _expire_slot(consultant_slot)
        out = StringIO()

        call_command('release_expired_slot_holds', stdout=out)

        consultant_slot.refresh_from_db()
        booking.refresh_from_db()
        assert 'Released 1 slot(s)' in out.getvalue()
        assert consultant_slot.status == ConsultantSlot.STATUS_OPEN
        assert booking.status == 'cancelled'

    def test_command_dry_run(self, consultant_slot):
        _create_booking(consultant_slot)
        _expire_slot(consultant_slot)
        out = StringIO()

        call_command('release_expired_slot_holds', '--dry-run', stdout=out)

        consultant_slot.refresh_from_db()
        assert 'Would release 1 slot(s)' in out.getvalue()
        assert consultant_slot.status == ConsultantSlot.STATUS_HELD


@pytest.mark.model
class TestSlotBookingForm:
    def _data(self, slot, **overrides):
        data = {
            'slot': slot.id,
            'full_name': 'Ada Lovelace',
            'email': 'ada@example.com',
            'payment_option': 'full',
        }
        data.update(overrides)
        return data

    def test_valid_open_slot(self, consultant_slot):
        form = SlotBookingForm(data=self._data(consultant_slot))

        assert form.is_valid(), form.errors
        assert form.cleaned_data['slot'] == consultant_slot

    def test_taken_slot_is_invalid(self, consultant_slot):
        consultant_slot.status = ConsultantSlot.STATUS_HELD
        consultant_slot.save(update_fields=['status'])

        form = SlotBookingForm(data=self._data(consultant_slot))

        assert not form.is_valid()
        assert 'slot' in form.errors

    def test_past_slot_is_invalid(self, consultant):
        slot = ConsultantSlot.objects.create(
            consultant=consultant,
            start=timezone.now() - timedelta(hours=1),
        )

        form = SlotBookingForm(data=self._data(slot))

        assert not form.is_valid()
        assert 'slot' in form.errors


@pytest.mark.view
class TestSlotBookingViews:
    @pytest.fixture(autouse=True)
    def _disable_ratelimit(self, settings):
        settings.RATELIMIT_ENABLE = False

    def test_consultant_detail_lists_open_slots(
        self, client, consultant, consultant_slot
    ):
        response = client.get(
            reverse('consultant_detail', args=[consultant.id])
        )

        assert response.status_code == 200
        assert consultant_slot in response.context['slots']
        assert b'Upcoming Sessions' in response.content

    def test_booking_page_shows_selected_slot(self, client, consultant_slot):
        response = client.get(
            reverse('booking') + f'?slot={consultant_slot.id}'
        )

        assert response.status_code == 200
        assert response.context['selected_slot'] == consultant_slot
        assert response.context['is_slot_booking'] is True
        assert response.context['deposit_amount'] == Decimal('7500.00')

    def test_booking_post_creates_booking_and_holds_slot(
        self, client, consultant_slot, user
    ):
        client.force_login(user)

        response = client.post(reverse('booking'), {
            'slot': consultant_slot.id,
            'full_name': 'Ada Lovelace',
            'email': 'ada@example.com',
            'phone_number': '08012345678',
            'payment_option': 'deposit',
            'message': 'See you soon.',
        })

        assert response.status_code == 302
        booking = Booking.objects.get(slot=consultant_slot)
        consultant_slot.refresh_from_db()
        assert booking.user == user
        assert booking.status == 'pending_payment'
        assert booking.payment_option == 'deposit'
        assert consultant_slot.status == ConsultantSlot.STATUS_HELD

        follow_up = client.get(reverse('booking'))
        assert follow_up.context['confirmed_booking'] == booking

    def test_booking_post_taken_slot_shows_error(
        self, client, consultant_slot
    ):
        consultant_slot.status = ConsultantSlot.STATUS_HELD
        consultant_slot.held_until = timezone.now() + timedelta(minutes=10)
        consultant_slot.save(update_fields=['status', 'held_until'])

        response = client.post(reverse('booking'), {
            'slot': consultant_slot.id,
            'full_name': 'Ada Lovelace',
            'email': 'ada@example.com',
            'payment_option': 'full',
        })

        assert response.status_code == 200
        assert 'no longer available' in response.content.decode()
        assert Booking.objects.count() == 0

    def test_booking_get_unavailable_slot_falls_back(self, client, consultant_slot):
        consultant_slot.status = ConsultantSlot.STATUS_HELD
        consultant_slot.save(update_fields=['status'])

        response = client.get(
            reverse('booking') + f'?slot={consultant_slot.id}'
        )

        assert response.status_code == 200
        assert response.context.get('is_slot_booking') is not True
        assert response.context['form'] is not None

    def test_free_form_booking_links_consultant(self, client, consultant):
        with patch(
            'yoga_app.views.booking_views.send_booking_confirmation_email.delay'
        ):
            response = client.post(reverse('booking'), {
                'full_name': 'Free Form',
                'email': 'free@example.com',
                'preferred_date': '2026-12-01',
                'preferred_time': 'Morning (8am-12pm)',
                'consultant': consultant.id,
            })

        assert response.status_code == 302
        booking = Booking.objects.get(email='free@example.com')
        assert booking.consultant == consultant
        assert booking.status == 'pending'


@pytest.mark.view
class TestTeacherSlotStatusSync:
    def test_cancelling_booking_reopens_slot(
        self, client, admin_user, consultant_slot
    ):
        booking = _create_booking(consultant_slot)
        client.force_login(admin_user)

        response = client.post(
            reverse('teacher_update_booking_status', args=[booking.id]),
            {'status': 'cancelled'},
        )

        assert response.status_code == 200
        booking.refresh_from_db()
        consultant_slot.refresh_from_db()
        assert booking.status == 'cancelled'
        assert consultant_slot.status == ConsultantSlot.STATUS_OPEN
        assert consultant_slot.held_until is None

    def test_confirming_booking_marks_slot_booked(
        self, client, admin_user, consultant_slot
    ):
        booking = _create_booking(consultant_slot)
        client.force_login(admin_user)

        response = client.post(
            reverse('teacher_update_booking_status', args=[booking.id]),
            {'status': 'confirmed'},
        )

        assert response.status_code == 200
        consultant_slot.refresh_from_db()
        assert consultant_slot.status == ConsultantSlot.STATUS_BOOKED
        assert consultant_slot.held_until is None
