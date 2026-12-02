"""Tests for Slice 4: bank transfers, proofs and staff verification."""
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from yoga_app.models import Booking, ConsultantSlot, Payment, PaymentProof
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


def _proof_file(name='receipt.png', content=b'\x89PNG\r\n\x1a\nreceipt'):
    return SimpleUploadedFile(name, content, content_type='image/png')


def _awaiting_payment(booking, amount=Decimal('7500.00')):
    return Payment.objects.create(
        user=booking.user,
        booking=booking,
        amount=amount,
        reference=f'bank-{booking.id}-{timezone.now().timestamp()}',
        purpose='booking',
        method='bank_transfer',
        status='awaiting_verification',
    )


@pytest.fixture
def bank_settings(settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path)
    settings.COMPANY_BANK_NAME = 'Zenith Bank'
    settings.COMPANY_BANK_ACCOUNT_NAME = 'Yoga Kailaasa Ltd'
    settings.COMPANY_BANK_ACCOUNT_NUMBER = '1234567890'
    settings.RATELIMIT_ENABLE = False
    return settings


@pytest.mark.service
class TestBankTransferService:
    def test_initiate_creates_payment_and_extends_hold(self, consultant_slot):
        booking = _create_booking(consultant_slot, payment_option='deposit')
        consultant_slot.refresh_from_db()
        consultant_slot.held_until = timezone.now() + timedelta(minutes=30)
        consultant_slot.save(update_fields=['held_until'])

        data = PaymentService.initiate_booking_bank_transfer(booking)

        payment = data['payment']
        consultant_slot.refresh_from_db()
        assert payment.method == 'bank_transfer'
        assert payment.status == 'pending'
        assert payment.purpose == 'booking'
        assert payment.amount == Decimal('7500.00')
        assert data['amount'] == Decimal('7500.00')
        assert consultant_slot.status == ConsultantSlot.STATUS_HELD
        assert consultant_slot.held_until > timezone.now() + timedelta(hours=23)

    def test_initiate_reuses_open_payment(self, consultant_slot):
        booking = _create_booking(consultant_slot)

        first = PaymentService.initiate_booking_bank_transfer(booking)['payment']
        second = PaymentService.initiate_booking_bank_transfer(booking)['payment']

        assert first.pk == second.pk
        assert Payment.objects.filter(
            booking=booking, method='bank_transfer'
        ).count() == 1

    def test_initiate_rejects_expired_hold(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        consultant_slot.refresh_from_db()
        consultant_slot.held_until = timezone.now() - timedelta(minutes=1)
        consultant_slot.save(update_fields=['held_until'])

        with pytest.raises(SlotUnavailable):
            PaymentService.initiate_booking_bank_transfer(booking)

        assert Payment.objects.filter(
            booking=booking, method='bank_transfer'
        ).count() == 0

    def test_initiate_rejects_cancelled_booking(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        booking.status = 'cancelled'
        booking.save(update_fields=['status'])

        with pytest.raises(ValueError):
            PaymentService.initiate_booking_bank_transfer(booking)

    def test_initiate_balance_after_deposit(self, consultant_slot):
        booking = _create_booking(consultant_slot, payment_option='deposit')
        booking.amount_paid = Decimal('7500.00')
        booking.payment_status = 'deposit_paid'
        booking.status = 'confirmed'
        booking.save(update_fields=[
            'amount_paid', 'payment_status', 'status',
        ])

        data = PaymentService.initiate_booking_bank_transfer(booking)

        assert data['amount'] == Decimal('17500.00')
        assert data['payment'].amount == Decimal('17500.00')

    def test_mark_submitted_updates_booking(self, consultant_slot):
        booking = _create_booking(consultant_slot)
        payment = PaymentService.initiate_booking_bank_transfer(booking)['payment']

        PaymentService.mark_bank_transfer_submitted(payment)

        payment.refresh_from_db()
        booking.refresh_from_db()
        assert payment.status == 'awaiting_verification'
        assert booking.status == 'pending_verification'

    def test_verify_credits_and_confirms(self, consultant_slot, admin_user):
        booking = _create_booking(consultant_slot)
        payment = PaymentService.initiate_booking_bank_transfer(booking)['payment']
        PaymentService.mark_bank_transfer_submitted(payment)

        PaymentService.verify_bank_transfer(
            payment, admin_user, note='Confirmed on statement'
        )

        payment.refresh_from_db()
        booking.refresh_from_db()
        consultant_slot.refresh_from_db()
        assert payment.status == 'success'
        assert payment.verified_by == admin_user
        assert payment.paid_at is not None
        assert 'Confirmed on statement' in payment.admin_note
        assert booking.amount_paid == Decimal('7500.00')
        assert booking.payment_status == 'deposit_paid'
        assert booking.status == 'confirmed'
        assert consultant_slot.status == ConsultantSlot.STATUS_BOOKED

    def test_verify_is_idempotent(self, consultant_slot, admin_user):
        booking = _create_booking(consultant_slot)
        payment = PaymentService.initiate_booking_bank_transfer(booking)['payment']

        PaymentService.verify_bank_transfer(payment, admin_user)
        PaymentService.verify_bank_transfer(payment, admin_user)

        booking.refresh_from_db()
        assert booking.amount_paid == Decimal('7500.00')

    def test_reject_reverts_to_pending_payment(self, consultant_slot, admin_user):
        booking = _create_booking(consultant_slot)
        payment = PaymentService.initiate_booking_bank_transfer(booking)['payment']
        PaymentService.mark_bank_transfer_submitted(payment)

        PaymentService.reject_bank_transfer(
            payment, admin_user, note='Wrong amount'
        )

        payment.refresh_from_db()
        booking.refresh_from_db()
        assert payment.status == 'failed'
        assert payment.verified_by == admin_user
        assert 'Wrong amount' in payment.admin_note
        assert booking.status == 'pending_payment'
        assert booking.amount_paid == Decimal('0.00')

    def test_reject_successful_payment_raises(
        self, consultant_slot, admin_user
    ):
        booking = _create_booking(consultant_slot)
        payment = PaymentService.initiate_booking_bank_transfer(booking)['payment']
        PaymentService.verify_bank_transfer(payment, admin_user)

        with pytest.raises(ValueError):
            PaymentService.reject_bank_transfer(payment, admin_user)

    def test_record_offline_payment_credits_booking(
        self, consultant_slot, admin_user
    ):
        booking = _create_booking(consultant_slot, payment_option='full')

        payment = PaymentService.record_offline_payment(
            booking, Decimal('10000.00'), admin_user, note='Cash deposit'
        )

        booking.refresh_from_db()
        assert payment.status == 'success'
        assert payment.method == 'manual'
        assert payment.verified_by == admin_user
        assert payment.admin_note == 'Cash deposit'
        assert booking.amount_paid == Decimal('10000.00')
        assert booking.payment_status == 'deposit_paid'
        assert booking.status == 'confirmed'

    def test_record_offline_rejects_overpayment(
        self, consultant_slot, admin_user
    ):
        booking = _create_booking(consultant_slot, payment_option='full')

        with pytest.raises(ValueError):
            PaymentService.record_offline_payment(
                booking, Decimal('30000.00'), admin_user
            )

        booking.refresh_from_db()
        assert booking.amount_paid == Decimal('0.00')

    def test_record_offline_rejects_full_paid(
        self, consultant_slot, admin_user
    ):
        booking = _create_booking(consultant_slot, payment_option='full')
        booking.amount_paid = Decimal('25000.00')
        booking.payment_status = 'paid'
        booking.save(update_fields=['amount_paid', 'payment_status'])

        with pytest.raises(ValueError):
            PaymentService.record_offline_payment(
                booking, Decimal('100.00'), admin_user
            )


@pytest.mark.view
class TestBankTransferPages:
    @pytest.fixture(autouse=True)
    def _bank_env(self, bank_settings):
        pass

    def test_choosing_bank_transfer_redirects(self, client, consultant_slot):
        booking = _create_booking(consultant_slot)
        token = BookingService.payment_token(booking)

        response = client.post(
            reverse('booking_payment', args=[token]),
            {'method': 'bank_transfer'},
        )

        assert response.status_code == 302
        assert response['Location'] == reverse(
            'booking_bank_transfer', args=[token]
        )

    def test_bank_page_shows_details(self, client, consultant_slot):
        booking = _create_booking(consultant_slot)
        token = BookingService.payment_token(booking)

        response = client.get(reverse('booking_bank_transfer', args=[token]))

        assert response.status_code == 200
        content = response.content.decode()
        assert 'Zenith Bank' in content
        assert '1234567890' in content
        assert '7500.00' in content
        assert response.context['payment'].method == 'bank_transfer'

    def test_bank_page_invalid_token_redirects(self, client):
        response = client.get(
            reverse('booking_bank_transfer', args=['bad-token'])
        )

        assert response.status_code == 302
        assert response['Location'] == reverse('booking')

    def test_bank_page_paid_booking_redirects(
        self, client, consultant_slot
    ):
        booking = _create_booking(consultant_slot, payment_option='full')
        booking.amount_paid = Decimal('25000.00')
        booking.payment_status = 'paid'
        booking.status = 'confirmed'
        booking.save(update_fields=[
            'amount_paid', 'payment_status', 'status',
        ])
        token = BookingService.payment_token(booking)

        response = client.get(reverse('booking_bank_transfer', args=[token]))

        assert response.status_code == 302
        assert response['Location'] == reverse(
            'booking_payment', args=[token]
        )

    def test_bank_page_expired_hold_redirects(
        self, client, consultant_slot
    ):
        booking = _create_booking(consultant_slot)
        consultant_slot.refresh_from_db()
        consultant_slot.held_until = timezone.now() - timedelta(minutes=1)
        consultant_slot.save(update_fields=['held_until'])
        token = BookingService.payment_token(booking)

        response = client.get(reverse('booking_bank_transfer', args=[token]))

        assert response.status_code == 302
        assert response['Location'] == reverse('booking')

    def test_upload_proof_submits_transfer(
        self, client, consultant_slot, tmp_path
    ):
        booking = _create_booking(consultant_slot)
        token = BookingService.payment_token(booking)

        response = client.post(
            reverse('booking_bank_transfer', args=[token]),
            {'file': _proof_file(), 'note': 'Paid from GTB'},
        )

        assert response.status_code == 302
        assert response['Location'] == reverse(
            'booking_bank_transfer', args=[token]
        )
        proof = PaymentProof.objects.get(payment__booking=booking)
        payment = proof.payment
        booking.refresh_from_db()
        assert proof.note == 'Paid from GTB'
        assert payment.status == 'awaiting_verification'
        assert booking.status == 'pending_verification'
        assert str(tmp_path) in proof.file.path
        assert 'payment-proofs' in proof.file.name

    def test_upload_invalid_extension_is_rejected(
        self, client, consultant_slot
    ):
        booking = _create_booking(consultant_slot)
        token = BookingService.payment_token(booking)

        response = client.post(
            reverse('booking_bank_transfer', args=[token]),
            {
                'file': SimpleUploadedFile(
                    'proof.txt', b'hello', content_type='text/plain'
                )
            },
        )

        assert response.status_code == 200
        assert PaymentProof.objects.count() == 0
        payment = Payment.objects.get(booking=booking)
        assert payment.status == 'pending'

    def test_submitted_page_shows_confirmation(
        self, client, consultant_slot
    ):
        booking = _create_booking(consultant_slot)
        token = BookingService.payment_token(booking)
        client.post(
            reverse('booking_bank_transfer', args=[token]),
            {'file': _proof_file()},
        )

        response = client.get(reverse('booking_bank_transfer', args=[token]))

        assert response.status_code == 200
        assert response.context['submitted'] is True
        assert b'Proof Received' in response.content

    def test_payment_page_sends_submitted_transfer_to_bank_page(
        self, client, consultant_slot
    ):
        booking = _create_booking(consultant_slot)
        token = BookingService.payment_token(booking)
        client.post(
            reverse('booking_bank_transfer', args=[token]),
            {'file': _proof_file()},
        )

        response = client.get(reverse('booking_payment', args=[token]))

        assert response.status_code == 302
        assert response['Location'] == reverse(
            'booking_bank_transfer', args=[token]
        )


@pytest.mark.view
class TestStaffPaymentVerification:
    @pytest.fixture(autouse=True)
    def _bank_env(self, bank_settings):
        pass

    def test_anonymous_is_redirected(self, client):
        response = client.get(reverse('teacher_payments'))

        assert response.status_code == 302
        assert 'login' in response['Location']

    def test_staff_sees_pending_payment(
        self, client, admin_user, consultant_slot
    ):
        booking = _create_booking(consultant_slot)
        payment = _awaiting_payment(booking)
        client.force_login(admin_user)

        response = client.get(reverse('teacher_payments'))

        assert response.status_code == 200
        assert payment in response.context['pending_payments']
        assert booking.full_name.encode() in response.content

    def test_staff_verifies_payment(
        self, client, admin_user, consultant_slot
    ):
        booking = _create_booking(consultant_slot)
        payment = _awaiting_payment(booking)
        client.force_login(admin_user)

        response = client.post(
            reverse('teacher_verify_payment', args=[payment.id]),
            {'action': 'verify', 'note': 'Seen in bank app'},
        )

        assert response.status_code == 302
        payment.refresh_from_db()
        booking.refresh_from_db()
        assert payment.status == 'success'
        assert payment.verified_by == admin_user
        assert booking.status == 'confirmed'
        assert booking.amount_paid == Decimal('7500.00')

    def test_staff_rejects_payment(
        self, client, admin_user, consultant_slot
    ):
        booking = _create_booking(consultant_slot)
        payment = _awaiting_payment(booking)
        booking.status = 'pending_verification'
        booking.save(update_fields=['status'])
        client.force_login(admin_user)

        response = client.post(
            reverse('teacher_verify_payment', args=[payment.id]),
            {'action': 'reject', 'note': 'No matching transfer'},
        )

        assert response.status_code == 302
        payment.refresh_from_db()
        booking.refresh_from_db()
        assert payment.status == 'failed'
        assert booking.status == 'pending_payment'

    def test_booking_detail_lists_payments(
        self, client, admin_user, consultant_slot
    ):
        booking = _create_booking(consultant_slot)
        _awaiting_payment(booking)
        client.force_login(admin_user)

        response = client.get(
            reverse('teacher_booking_detail', args=[booking.id])
        )

        assert response.status_code == 200
        content = response.content.decode()
        assert 'Payments' in content
        assert 'Record Offline Payment' in content
        assert 'Bank transfer' in content

    def test_staff_records_offline_payment(
        self, client, admin_user, consultant_slot
    ):
        booking = _create_booking(consultant_slot, payment_option='full')
        client.force_login(admin_user)

        response = client.post(
            reverse('teacher_record_payment', args=[booking.id]),
            {
                'amount': '10000.00',
                'method': 'manual',
                'note': 'Cash at studio',
            },
        )

        assert response.status_code == 302
        booking.refresh_from_db()
        assert booking.amount_paid == Decimal('10000.00')
        assert booking.payments.filter(status='success').count() == 1

    def test_staff_invalid_amount_shows_error(
        self, client, admin_user, consultant_slot
    ):
        booking = _create_booking(consultant_slot)
        client.force_login(admin_user)

        response = client.post(
            reverse('teacher_record_payment', args=[booking.id]),
            {'amount': 'not-a-number'},
            follow=True,
        )

        assert response.status_code == 200
        assert b'valid payment amount' in response.content
        assert booking.payments.count() == 0

    def test_proof_download_is_staff_only(
        self, client, admin_user, consultant_slot, tmp_path
    ):
        booking = _create_booking(consultant_slot)
        payment = _awaiting_payment(booking)
        content = b'private receipt bytes'
        proof = PaymentProof.objects.create(
            payment=payment,
            file=SimpleUploadedFile('receipt.png', content),
        )

        anonymous = client.get(
            reverse('payment_proof_download', args=[proof.id])
        )
        assert anonymous.status_code == 302

        client.force_login(admin_user)
        response = client.get(
            reverse('payment_proof_download', args=[proof.id])
        )
        assert response.status_code == 200
        assert b''.join(response.streaming_content) == content

    def test_admin_action_verifies_transfer(
        self, admin_client, consultant_slot
    ):
        booking = _create_booking(consultant_slot)
        payment = _awaiting_payment(booking)

        response = admin_client.post(
            reverse('admin:yoga_app_payment_changelist'),
            {
                'action': 'verify_bank_transfers',
                '_selected_action': [str(payment.id)],
            },
            follow=True,
        )

        assert response.status_code == 200
        payment.refresh_from_db()
        assert payment.status == 'success'
