"""Tests for Slice 3: Paystack booking payments and webhook fulfilment."""
import hashlib
import hmac
import json
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.urls import reverse
from django.utils import timezone

from yoga_app.models import Booking, ConsultantSlot, Payment
from yoga_app.services.booking_service import BookingService, SlotUnavailable
from yoga_app.services.payment_service import PaymentService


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


def _webhook_event(payment, booking, amount_kobo=None):
    if amount_kobo is None:
        amount_kobo = int(payment.amount * 100)
    return {
        'event': 'charge.success',
        'data': {
            'reference': payment.reference,
            'status': 'success',
            'amount': amount_kobo,
            'customer': {'email': booking.email},
            'metadata': {
                'booking_id': booking.id,
                'payment_id': payment.id,
                'our_reference': payment.reference,
                'purpose': 'booking',
            },
        },
    }


@pytest.mark.service
class TestBookingPaymentAmounts:
    def test_deposit_amount_due_and_kind(self, consultant_slot):
        booking = _create_booking(consultant_slot, payment_option='deposit')

        assert PaymentService.booking_amount_due(booking) == Decimal('7500.00')
        assert PaymentService.booking_payment_kind(booking) == 'deposit'

    def test_full_amount_due_and_kind(self, consultant_slot):
        booking = _create_booking(consultant_slot, payment_option='full')

        assert PaymentService.booking_amount_due(booking) == Decimal('25000.00')
        assert PaymentService.booking_payment_kind(booking) == 'full'

    def test_balance_due_after_deposit(self, consultant_slot):
        booking = _create_booking(consultant_slot, payment_option='deposit')
        booking.amount_paid = Decimal('7500.00')
        booking.payment_status = 'deposit_paid'
        booking.status = 'confirmed'
        booking.save(update_fields=[
            'amount_paid', 'payment_status', 'status',
        ])

        assert PaymentService.booking_amount_due(booking) == Decimal('17500.00')
        assert PaymentService.booking_payment_kind(booking) == 'balance'

    def test_fully_paid_has_no_amount_due(self, consultant_slot):
        booking = _create_booking(consultant_slot, payment_option='full')
        booking.amount_paid = Decimal('25000.00')
        booking.payment_status = 'paid'
        booking.status = 'confirmed'
        booking.save(update_fields=[
            'amount_paid', 'payment_status', 'status',
        ])

        assert PaymentService.booking_amount_due(booking) == Decimal('0.00')


@pytest.mark.service
class TestInitiateBookingPayment:
    def test_deposit_creates_pending_payment(self, consultant_slot):
        booking = _create_booking(consultant_slot, payment_option='deposit')

        data = PaymentService.initiate_booking_payment(booking)

        payment = data['payment']
        assert payment.purpose == 'booking'
        assert payment.method == 'paystack'
        assert payment.status == 'pending'
        assert payment.booking == booking
        assert payment.amount == Decimal('7500.00')
        assert data['amount'] == Decimal('7500.00')
        assert data['amount_kobo'] == 750000

    def test_initiation_shortens_slot_hold(self, consultant_slot, settings):
        settings.BOOKING_PAYSTACK_HOLD_MINUTES = 30
        booking = _create_booking(consultant_slot, payment_option='full')

        before = timezone.now()
        PaymentService.initiate_booking_payment(booking)

        consultant_slot.refresh_from_db()
        expected = before + timedelta(minutes=30)
        assert consultant_slot.status == ConsultantSlot.STATUS_HELD
        assert abs(
            (consultant_slot.held_until - expected).total_seconds()
        ) < 120

    def test_initiation_uses_authenticated_payer(
        self, consultant_slot, user
    ):
        booking = _create_booking(consultant_slot)
        booking.user = None
        booking.save(update_fields=['user'])

        data = PaymentService.initiate_booking_payment(booking, user=user)

        assert data['payment'].user == user

    def test_expired_hold_is_rejected(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        consultant_slot.refresh_from_db()
        consultant_slot.held_until = timezone.now() - timedelta(minutes=1)
        consultant_slot.save(update_fields=['held_until'])

        with pytest.raises(SlotUnavailable):
            PaymentService.initiate_booking_payment(booking)

        assert Payment.objects.filter(booking=booking).count() == 0

    def test_cancelled_booking_is_rejected(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        booking.status = 'cancelled'
        booking.save(update_fields=['status'])

        with pytest.raises(ValueError):
            PaymentService.initiate_booking_payment(booking)

    def test_fully_paid_booking_is_rejected(self, consultant_slot):
        booking = _create_booking(consultant_slot, payment_option='full')
        booking.amount_paid = Decimal('25000.00')
        booking.payment_status = 'paid'
        booking.save(update_fields=['amount_paid', 'payment_status'])

        with pytest.raises(ValueError):
            PaymentService.initiate_booking_payment(booking)


@pytest.mark.service
class TestPaymentTokens:
    def test_token_round_trip(self, consultant_slot):
        booking = _create_booking(consultant_slot)

        token = BookingService.payment_token(booking)
        resolved = BookingService.get_booking_by_payment_token(token)

        assert resolved == booking

    def test_tampered_token_is_invalid(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        token = BookingService.payment_token(booking)

        assert BookingService.get_booking_by_payment_token(
            token + 'tampered'
        ) is None

    def test_garbage_token_is_invalid(self):
        assert BookingService.get_booking_by_payment_token('not-a-token') is None


@pytest.mark.service
class TestBookingWebhookFulfilment:
    def test_successful_deposit_payment_confirms_booking(
        self, consultant_slot
    ):
        booking = _create_booking(consultant_slot, payment_option='deposit')
        payment = PaymentService.initiate_booking_payment(booking)['payment']

        success, message = PaymentService.process_webhook(
            _webhook_event(payment, booking)
        )

        assert success is True
        payment.refresh_from_db()
        booking.refresh_from_db()
        consultant_slot.refresh_from_db()
        assert payment.status == 'success'
        assert payment.paid_at is not None
        assert booking.amount_paid == Decimal('7500.00')
        assert booking.payment_status == 'deposit_paid'
        assert booking.status == 'confirmed'
        assert consultant_slot.status == ConsultantSlot.STATUS_BOOKED

    def test_full_payment_marks_booking_paid(self, consultant_slot):
        booking = _create_booking(consultant_slot, payment_option='full')
        payment = PaymentService.initiate_booking_payment(booking)['payment']

        PaymentService.process_webhook(_webhook_event(payment, booking))

        booking.refresh_from_db()
        assert booking.amount_paid == Decimal('25000.00')
        assert booking.payment_status == 'paid'

    def test_webhook_is_idempotent(self, consultant_slot):
        booking = _create_booking(consultant_slot, payment_option='deposit')
        payment = PaymentService.initiate_booking_payment(booking)['payment']
        event = _webhook_event(payment, booking)

        PaymentService.process_webhook(event)
        PaymentService.process_webhook(event)

        booking.refresh_from_db()
        assert booking.amount_paid == Decimal('7500.00')

    def test_amount_mismatch_is_rejected(self, consultant_slot):
        booking = _create_booking(consultant_slot, payment_option='deposit')
        payment = PaymentService.initiate_booking_payment(booking)['payment']

        success, message = PaymentService.process_webhook(
            _webhook_event(payment, booking, amount_kobo=1000)
        )

        assert success is False
        assert 'mismatch' in message.lower()
        payment.refresh_from_db()
        booking.refresh_from_db()
        assert payment.status == 'pending'
        assert booking.amount_paid == Decimal('0.00')

    def test_unknown_booking_payment_is_rejected(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        event = {
            'event': 'charge.success',
            'data': {
                'reference': 'unknown-ref',
                'status': 'success',
                'amount': 750000,
                'customer': {'email': booking.email},
                'metadata': {
                    'booking_id': booking.id,
                    'our_reference': 'unknown-ref',
                    'purpose': 'booking',
                },
            },
        }

        success, message = PaymentService.process_webhook(event)

        assert success is False
        assert 'not found' in message.lower()

    def test_payment_for_cancelled_booking_adds_admin_note(
        self, consultant_slot
    ):
        booking = _create_booking(consultant_slot, payment_option='deposit')
        payment = PaymentService.initiate_booking_payment(booking)['payment']
        booking.status = 'cancelled'
        booking.save(update_fields=['status'])

        success, message = PaymentService.process_webhook(
            _webhook_event(payment, booking)
        )

        payment.refresh_from_db()
        booking.refresh_from_db()
        assert success is True  # webhook accepted, fulfilment flagged
        assert booking.status == 'cancelled'
        assert booking.amount_paid == Decimal('0.00')
        assert 'cancelled booking' in payment.admin_note.lower()

    def test_non_success_event_is_ignored(self):
        success, message = PaymentService.process_webhook({
            'event': 'charge.failed',
            'data': {'status': 'failed'},
        })

        assert success is False
        assert 'charge.success' in message


@pytest.mark.view
@pytest.mark.integration
class TestBookingPaymentView:
    @pytest.fixture(autouse=True)
    def _disable_ratelimit(self, settings):
        settings.RATELIMIT_ENABLE = False

    def test_invalid_token_redirects(self, client):
        response = client.get(
            reverse('booking_payment', args=['not-a-token'])
        )

        assert response.status_code == 302
        assert response['Location'] == reverse('booking')

    def test_get_shows_amount_due(self, client, consultant_slot):
        booking = _create_booking(consultant_slot, payment_option='deposit')
        token = BookingService.payment_token(booking)

        response = client.get(reverse('booking_payment', args=[token]))

        assert response.status_code == 200
        assert response.context['amount_due'] == Decimal('7500.00')
        assert response.context['payment_kind'] == 'deposit'
        assert 'Pay by bank transfer' in response.content.decode()
        assert 'by card' in response.content.decode()

    def test_cancelled_booking_redirects(self, client, consultant_slot):
        booking = _create_booking(consultant_slot)
        booking.status = 'cancelled'
        booking.save(update_fields=['status'])
        token = BookingService.payment_token(booking)

        response = client.get(reverse('booking_payment', args=[token]))

        assert response.status_code == 302
        assert response['Location'] == reverse('booking')

    def test_paid_booking_shows_paid_state(self, client, consultant_slot):
        booking = _create_booking(consultant_slot, payment_option='full')
        booking.amount_paid = Decimal('25000.00')
        booking.payment_status = 'paid'
        booking.status = 'confirmed'
        booking.save(update_fields=[
            'amount_paid', 'payment_status', 'status',
        ])
        token = BookingService.payment_token(booking)

        response = client.get(reverse('booking_payment', args=[token]))

        assert response.status_code == 200
        assert response.context['is_paid'] is True

    def test_expired_hold_is_flagged(self, client, consultant_slot):
        booking = _create_booking(consultant_slot)
        consultant_slot.refresh_from_db()
        consultant_slot.held_until = timezone.now() - timedelta(minutes=1)
        consultant_slot.save(update_fields=['held_until'])
        token = BookingService.payment_token(booking)

        response = client.get(reverse('booking_payment', args=[token]))

        assert response.status_code == 200
        assert response.context['hold_expired'] is True

    def test_expired_hold_post_does_not_create_payment(
        self, client, consultant_slot
    ):
        booking = _create_booking(consultant_slot)
        consultant_slot.refresh_from_db()
        consultant_slot.held_until = timezone.now() - timedelta(minutes=1)
        consultant_slot.save(update_fields=['held_until'])
        token = BookingService.payment_token(booking)

        response = client.post(reverse('booking_payment', args=[token]))

        assert response.status_code == 302
        assert response['Location'] == reverse('booking')
        assert Payment.objects.filter(booking=booking).count() == 0

    def test_post_starts_checkout(self, client, consultant_slot):
        booking = _create_booking(consultant_slot, payment_option='deposit')
        token = BookingService.payment_token(booking)

        response = client.post(reverse('booking_payment', args=[token]))

        assert response.status_code == 200
        payment = Payment.objects.get(booking=booking)
        assert payment.status == 'pending'
        assert payment.amount == Decimal('7500.00')
        assert 'public_key' in response.context
        assert response.context['amount_kobo'] == 750000


@pytest.mark.view
@pytest.mark.integration
class TestBookingPaymentVerification:
    @pytest.fixture(autouse=True)
    def _disable_ratelimit(self, settings):
        settings.RATELIMIT_ENABLE = False

    @patch('yoga_app.services.payment_service.requests.get')
    def test_verify_confirms_booking_and_redirects(
        self, mock_get, client, consultant_slot
    ):
        booking = _create_booking(consultant_slot, payment_option='deposit')
        payment = PaymentService.initiate_booking_payment(booking)['payment']

        mock_get.return_value.status_code = 200
        mock_get.return_value.raise_for_status = lambda: None
        mock_get.return_value.json.return_value = {
            'status': True,
            'data': {
                'status': 'success',
                'reference': payment.reference,
                'amount': int(payment.amount * 100),
                'customer': {'email': booking.email},
                'metadata': {
                    'booking_id': booking.id,
                    'our_reference': payment.reference,
                    'purpose': 'booking',
                },
            },
        }

        response = client.get(
            reverse('verify_payment') + f'?reference={payment.reference}'
        )

        assert response.status_code == 302
        assert response['Location'] == reverse('booking')
        booking.refresh_from_db()
        payment.refresh_from_db()
        assert payment.status == 'success'
        assert booking.status == 'confirmed'

    @patch('yoga_app.services.payment_service.requests.get')
    def test_verify_amount_mismatch_does_not_confirm(
        self, mock_get, client, consultant_slot
    ):
        booking = _create_booking(consultant_slot, payment_option='deposit')
        payment = PaymentService.initiate_booking_payment(booking)['payment']

        mock_get.return_value.status_code = 200
        mock_get.return_value.raise_for_status = lambda: None
        mock_get.return_value.json.return_value = {
            'status': True,
            'data': {
                'status': 'success',
                'reference': payment.reference,
                'amount': 1000,
                'customer': {'email': booking.email},
                'metadata': {
                    'booking_id': booking.id,
                    'our_reference': payment.reference,
                    'purpose': 'booking',
                },
            },
        }

        response = client.get(
            reverse('verify_payment') + f'?reference={payment.reference}'
        )

        assert response.status_code == 302
        assert response['Location'] == reverse('booking')
        booking.refresh_from_db()
        payment.refresh_from_db()
        assert payment.status == 'pending'
        assert booking.status == 'pending_payment'


@pytest.mark.view
@pytest.mark.integration
class TestPaystackWebhookView:
    @pytest.fixture(autouse=True)
    def _webhook_secret(self, settings):
        settings.PAYSTACK_SECRET_KEY = 'sk_test_webhook'

    def _post(self, client, payload, signature=None):
        body = json.dumps(payload)
        if signature is None:
            signature = hmac.new(
                b'sk_test_webhook', body.encode('utf-8'), hashlib.sha512
            ).hexdigest()
        return client.post(
            reverse('paystack_webhook'),
            data=body,
            content_type='application/json',
            HTTP_X_PAYSTACK_SIGNATURE=signature,
        )

    def test_valid_webhook_confirms_booking(self, client, consultant_slot):
        booking = _create_booking(consultant_slot, payment_option='deposit')
        payment = PaymentService.initiate_booking_payment(booking)['payment']

        response = self._post(client, _webhook_event(payment, booking))

        assert response.status_code == 200
        booking.refresh_from_db()
        payment.refresh_from_db()
        assert payment.status == 'success'
        assert booking.status == 'confirmed'

    def test_invalid_signature_is_rejected(self, client, consultant_slot):
        booking = _create_booking(consultant_slot)
        payment = PaymentService.initiate_booking_payment(booking)['payment']

        response = self._post(
            client, _webhook_event(payment, booking), signature='bad-signature'
        )

        assert response.status_code == 400
        payment.refresh_from_db()
        assert payment.status == 'pending'


@pytest.mark.view
class TestBookingConfirmationPaymentLink:
    @pytest.fixture(autouse=True)
    def _disable_ratelimit(self, settings):
        settings.RATELIMIT_ENABLE = False

    def test_confirmation_panel_exposes_payment_link(
        self, client, consultant_slot
    ):
        response = client.post(reverse('booking'), {
            'slot': consultant_slot.id,
            'full_name': 'Ada Lovelace',
            'email': 'ada@example.com',
            'payment_option': 'deposit',
        })
        assert response.status_code == 302

        follow_up = client.get(reverse('booking'))

        booking = Booking.objects.get(slot=consultant_slot)
        payment_info = follow_up.context['confirmation_payment']
        assert payment_info is not None
        assert payment_info['amount_due'] == Decimal('7500.00')
        assert payment_info['kind'] == 'deposit'
        assert reverse(
            'booking_payment', args=[payment_info['token']]
        ) in follow_up.content.decode()

    def test_paid_booking_panel_hides_payment_link(
        self, client, consultant_slot
    ):
        booking = _create_booking(consultant_slot, payment_option='full')
        booking.amount_paid = Decimal('25000.00')
        booking.payment_status = 'paid'
        booking.status = 'confirmed'
        booking.save(update_fields=[
            'amount_paid', 'payment_status', 'status',
        ])
        session = client.session
        session['booking_confirmation_id'] = booking.id
        session.save()

        response = client.get(reverse('booking'))

        assert response.context['confirmation_paid'] is True
        assert response.context['confirmation_payment'] is None
        assert b'Session confirmed' in response.content
        assert b'Pay now' not in response.content

    def test_free_form_confirmation_has_no_payment_link(
        self, client, consultant
    ):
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

        # Free-form requests are not reserved in the session for confirmation.
        follow_up = client.get(reverse('booking'))
        assert follow_up.context.get('confirmed_booking') is None
