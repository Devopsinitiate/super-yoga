"""Admin smoke tests for the Phase 1 booking models."""
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from yoga_app.models import Payment, PaymentProof


@pytest.mark.django_db
class TestBookingAdmin:
    def test_slot_changelist(self, admin_client):
        url = reverse('admin:yoga_app_consultantslot_changelist')
        assert admin_client.get(url).status_code == 200

    def test_booking_changelist(self, admin_client):
        url = reverse('admin:yoga_app_booking_changelist')
        assert admin_client.get(url).status_code == 200

    def test_payment_changelist(self, admin_client):
        url = reverse('admin:yoga_app_payment_changelist')
        assert admin_client.get(url).status_code == 200

    def test_payment_proof_change_page(self, admin_client, booking, tmp_path):
        payment = Payment.objects.create(
            booking=booking,
            amount=Decimal('100.00'),
            reference='admin-proof-ref',
            purpose='booking',
            method='bank_transfer',
            status='awaiting_verification',
        )
        with override_settings(PRIVATE_MEDIA_ROOT=str(tmp_path)):
            proof = PaymentProof.objects.create(
                payment=payment,
                file=SimpleUploadedFile('receipt.pdf', b'%PDF-1.4 x'),
            )
            url = reverse(
                'admin:yoga_app_paymentproof_change', args=[proof.id]
            )
            response = admin_client.get(url)

        assert response.status_code == 200
        assert b'payment-proofs/' in response.content
