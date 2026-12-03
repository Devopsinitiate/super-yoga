import json
import uuid
import hmac
import hashlib
import logging
from datetime import timedelta
from decimal import Decimal

import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from yoga_app.models import (
    Payment, Course, User, UserProfile, Booking, ConsultantSlot,
)
from yoga_app.services.booking_service import BookingService, SlotUnavailable

logger = logging.getLogger(__name__)


class PaymentService:
    # ── Course payments ──────────────────────────────────────────────────────

    @staticmethod
    def initiate_payment(user, course):
        user_email = user.email or f"{user.username}@example.com"
        amount_kobo = int(course.price * 100)
        transaction_reference = str(uuid.uuid4())

        with transaction.atomic():
            payment = Payment.objects.create(
                user=user,
                course=course,
                amount=course.price,
                status='pending',
                reference=transaction_reference,
                purpose='course',
                method='paystack',
            )

        paystack_metadata = {
            'course_id': course.id,
            'payment_id': payment.id,
            'our_reference': transaction_reference,
            'user_id': user.id,
            'purpose': 'course',
        }

        return {
            'course': course,
            'amount_kobo': amount_kobo,
            'email': user_email,
            'public_key': settings.PAYSTACK_PUBLIC_KEY,
            'metadata_json': json.dumps(paystack_metadata),
            'transaction_reference': transaction_reference,
            'payment': payment,
        }

    # ── Booking payments ─────────────────────────────────────────────────────

    @staticmethod
    def booking_amount_due(booking):
        """Amount due on the next booking payment (deposit, full or balance)."""
        if booking.amount_paid and booking.amount_paid > 0:
            return booking.balance_due
        if booking.payment_option == 'deposit' and booking.deposit_amount > 0:
            return min(booking.deposit_amount, booking.total_amount)
        return booking.total_amount

    @staticmethod
    def booking_payment_kind(booking):
        """Human-readable purpose of the next payment."""
        if booking.amount_paid and booking.amount_paid > 0:
            return 'balance'
        if (
            booking.payment_option == 'deposit'
            and booking.deposit_amount > 0
            and booking.deposit_amount < booking.total_amount
        ):
            return 'deposit'
        return 'full'

    @staticmethod
    def initiate_booking_payment(booking, user=None):
        """Create a pending Paystack payment for a booking or its balance."""
        with transaction.atomic():
            booking = (
                Booking.objects.select_for_update()
                .get(pk=booking.pk)
            )

            if booking.status not in ('pending_payment', 'confirmed'):
                raise ValueError('This booking is not open for payment.')

            amount = PaymentService.booking_amount_due(booking)
            if amount <= 0:
                raise ValueError('There is no balance due on this booking.')

            now = timezone.now()
            slot = None
            if booking.slot_id:
                slot = (
                    ConsultantSlot.objects.select_for_update()
                    .filter(pk=booking.slot_id)
                    .first()
                )
            if slot and booking.status == 'pending_payment':
                if (
                    slot.status != ConsultantSlot.STATUS_HELD
                    or not slot.held_until
                    or slot.held_until <= now
                ):
                    raise SlotUnavailable(
                        'The hold on this session has expired. '
                        'Please book another time.'
                    )
                # Card checkout gets the shorter Paystack hold window.
                slot.held_until = now + timedelta(
                    minutes=settings.BOOKING_PAYSTACK_HOLD_MINUTES
                )
                slot.save(update_fields=['held_until', 'updated_at'])

            reference = str(uuid.uuid4())
            payer = booking.user or (
                user if getattr(user, 'is_authenticated', False) else None
            )
            payment = Payment.objects.create(
                user=payer,
                booking=booking,
                amount=amount,
                reference=reference,
                purpose='booking',
                method='paystack',
                status='pending',
            )

        paystack_metadata = {
            'booking_id': booking.id,
            'payment_id': payment.id,
            'our_reference': reference,
            'user_id': payer.id if payer else None,
            'purpose': 'booking',
        }

        return {
            'booking': booking,
            'payment': payment,
            'amount': amount,
            'amount_kobo': int(amount * 100),
            'email': payer.email if payer and payer.email else booking.email,
            'public_key': settings.PAYSTACK_PUBLIC_KEY,
            'metadata_json': json.dumps(paystack_metadata),
            'transaction_reference': reference,
        }

    # ── Bank-transfer payments ───────────────────────────────────────────────

    @staticmethod
    def initiate_booking_bank_transfer(booking, user=None):
        """Ensure an open bank-transfer payment exists for this booking.

        Reuses an existing pending/awaiting payment when the amount still
        matches, so refreshing the page does not flood the ledger.
        """
        with transaction.atomic():
            booking = Booking.objects.select_for_update().get(pk=booking.pk)

            if booking.status not in (
                'pending_payment', 'pending_verification', 'confirmed'
            ):
                raise ValueError('This booking is not open for payment.')

            amount = PaymentService.booking_amount_due(booking)
            if amount <= 0:
                raise ValueError('There is no balance due on this booking.')

            now = timezone.now()
            slot = None
            if booking.slot_id:
                slot = (
                    ConsultantSlot.objects.select_for_update()
                    .filter(pk=booking.slot_id)
                    .first()
                )

            if slot is not None and booking.status in (
                'pending_payment', 'pending_verification'
            ):
                if (
                    slot.status != ConsultantSlot.STATUS_HELD
                    or not slot.held_until
                    or slot.held_until <= now
                ):
                    raise SlotUnavailable(
                        'The hold on this session has expired. '
                        'Please book another time.'
                    )

            payment = (
                Payment.objects.select_for_update()
                .filter(
                    booking=booking,
                    purpose='booking',
                    method='bank_transfer',
                    status__in=('pending', 'awaiting_verification'),
                )
                .order_by('-created_at')
                .first()
            )

            created = False
            if payment is not None and payment.amount != amount:
                payment.status = 'failed'
                PaymentService._append_admin_note(
                    payment,
                    'Superseded by a new bank-transfer payment for the '
                    'current amount due.',
                )
                payment.save(update_fields=['status', 'updated_at'])
                payment = None

            if payment is None:
                payer = booking.user or (
                    user if getattr(user, 'is_authenticated', False) else None
                )
                payment = Payment.objects.create(
                    user=payer,
                    booking=booking,
                    amount=amount,
                    reference=str(uuid.uuid4()),
                    purpose='booking',
                    method='bank_transfer',
                    status='pending',
                )
                created = True

            # A new transfer switches the hold to the bank-transfer window
            # (this matters when the visitor had started card checkout).
            if (
                created
                and slot is not None
                and booking.status in ('pending_payment', 'pending_verification')
            ):
                target = now + timedelta(
                    hours=settings.BOOKING_BANK_TRANSFER_HOLD_HOURS
                )
                slot.held_until = target
                if slot.status == ConsultantSlot.STATUS_OPEN:
                    slot.status = ConsultantSlot.STATUS_HELD
                slot.save(update_fields=['status', 'held_until', 'updated_at'])

        return {
            'booking': booking,
            'payment': payment,
            'amount': amount,
            'amount_kobo': int(amount * 100),
        }

    @staticmethod
    def mark_bank_transfer_submitted(payment):
        """Mark a bank transfer as awaiting staff verification."""
        with transaction.atomic():
            payment = (
                Payment.objects.select_for_update()
                .get(pk=payment.pk)
            )
            booking = (
                Booking.objects.select_for_update()
                .get(pk=payment.booking_id)
            )
            payment.status = 'awaiting_verification'
            payment.save(update_fields=['status', 'updated_at'])
            if booking.status == 'pending_payment':
                booking.status = 'pending_verification'
                booking.save(update_fields=['status', 'updated_at'])
            return booking

    @staticmethod
    def verify_bank_transfer(payment, staff_user, note=''):
        """Confirm a bank transfer and fulfil the related booking."""
        with transaction.atomic():
            payment = Payment.objects.select_for_update().get(pk=payment.pk)
            if payment.method != 'bank_transfer':
                raise ValueError('This is not a bank-transfer payment.')
            if payment.status == 'success':
                return payment
            if payment.status not in ('pending', 'awaiting_verification'):
                raise ValueError('This payment cannot be verified.')

            if note:
                PaymentService._append_admin_note(payment, note)

            now = timezone.now()
            payment.status = 'success'
            payment.paid_at = now
            payment.verified_at = now
            payment.verified_by = staff_user
            payment.save(update_fields=[
                'status', 'paid_at', 'verified_at', 'verified_by', 'updated_at',
            ])
            PaymentService._fulfill_payment(payment)
        return payment

    @staticmethod
    def reject_bank_transfer(payment, staff_user, note=''):
        """Reject a bank transfer and let the visitor try again."""
        with transaction.atomic():
            payment = Payment.objects.select_for_update().get(pk=payment.pk)
            if payment.method != 'bank_transfer':
                raise ValueError('This is not a bank-transfer payment.')
            if payment.status == 'success':
                raise ValueError('Successful payments cannot be rejected.')

            if note:
                PaymentService._append_admin_note(payment, note)

            now = timezone.now()
            payment.status = 'failed'
            payment.verified_at = now
            payment.verified_by = staff_user
            payment.save(update_fields=[
                'status', 'verified_at', 'verified_by', 'updated_at',
            ])

            booking = (
                Booking.objects.select_for_update()
                .filter(pk=payment.booking_id)
                .first()
            )
            if booking and booking.status == 'pending_verification':
                booking.status = 'pending_payment'
                booking.save(update_fields=['status', 'updated_at'])
        return payment

    @staticmethod
    def record_offline_payment(
        booking, amount, staff_user, method='manual', note=''
    ):
        """Record a cash/offline payment and credit it to the booking."""
        if method not in ('manual', 'bank_transfer'):
            raise ValueError('Unsupported offline payment method.')

        amount = Decimal(amount)
        with transaction.atomic():
            booking = Booking.objects.select_for_update().get(pk=booking.pk)
            balance = booking.balance_due
            if amount <= 0:
                raise ValueError('Payment amount must be greater than zero.')
            if balance <= 0:
                raise ValueError('This booking is already paid in full.')
            if amount > balance:
                raise ValueError(
                    f'Amount exceeds the outstanding balance of {balance}.'
                )

            now = timezone.now()
            payment = Payment.objects.create(
                user=booking.user,
                booking=booking,
                amount=amount,
                reference=f"manual-{uuid.uuid4().hex}",
                purpose='booking',
                method=method,
                status='success',
                paid_at=now,
                verified_at=now,
                verified_by=staff_user,
                admin_note=note,
            )
            PaymentService._fulfill_booking_payment(payment)
        return payment

    # ── Verification & webhook ───────────────────────────────────────────────

    @staticmethod
    def verify_payment(reference):
        headers = {
            "Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}",
            "Content-Type": "application/json",
        }
        verification_url = f"{settings.PAYSTACK_BASE_URL}/transaction/verify/{reference}"

        response = requests.get(verification_url, headers=headers, timeout=15)
        response.raise_for_status()
        data = response.json()

        if data['status'] and data['data']['status'] == 'success':
            try:
                with transaction.atomic():
                    payment = (
                        Payment.objects.select_for_update()
                        .filter(reference=reference)
                        .first()
                    )
                    if payment and payment.purpose == 'booking' and not (
                        PaymentService._amount_matches(
                            payment, data['data'].get('amount')
                        )
                    ):
                        logger.error(
                            "Verify amount mismatch for booking ref %s: "
                            "expected %s kobo, got %s",
                            reference,
                            int(payment.amount * 100),
                            data['data'].get('amount'),
                        )
                        return False, {
                            'message': 'Payment amount did not match.',
                            'gateway_response': (
                                'The amount paid did not match the booking.'
                            ),
                        }
                    if payment and payment.status != 'success':
                        now = timezone.now()
                        payment.status = 'success'
                        payment.paid_at = now
                        payment.verified_at = now
                        payment.save(update_fields=[
                            'status', 'paid_at', 'verified_at', 'updated_at',
                        ])
                        PaymentService._fulfill_payment(payment)
            except Exception as e:
                logger.warning(
                    "Post-verify fulfillment failed for ref %s: %s",
                    reference, e,
                )
            return True, data
        else:
            gateway_response = data['data'].get(
                'gateway_response', 'No specific response.'
            )
            return False, {
                'message': data.get('message', 'Payment failed'),
                'gateway_response': gateway_response,
            }

    @staticmethod
    def process_webhook(event_data):
        event_type = event_data.get('event')
        transaction_data = event_data.get('data')

        if event_type != 'charge.success' or not transaction_data:
            return False, "Not a charge.success event"

        paystack_reference = transaction_data.get('reference')
        status = transaction_data.get('status')
        amount_kobo = transaction_data.get('amount')
        customer_email = transaction_data.get('customer', {}).get('email')
        metadata = transaction_data.get('metadata') or {}

        course_id_from_meta = metadata.get('course_id')
        user_id_from_meta = metadata.get('user_id')
        our_generated_reference_from_meta = metadata.get('our_reference')
        metadata_says_booking = (
            bool(metadata.get('booking_id'))
            or metadata.get('purpose') == 'booking'
        )

        if status != 'success':
            return False, f"Payment status: {status}"

        try:
            with transaction.atomic():
                payment = PaymentService._find_payment(
                    our_generated_reference_from_meta,
                    paystack_reference,
                    for_update=True,
                )

                if payment is None and metadata_says_booking:
                    logger.error(
                        "Booking webhook has no matching Payment record "
                        "(our_ref=%s, paystack_ref=%s)",
                        our_generated_reference_from_meta, paystack_reference,
                    )
                    return False, "Booking payment record not found"

                if payment is None:
                    payment = PaymentService._find_or_create_payment(
                        our_generated_reference_from_meta,
                        paystack_reference,
                        course_id_from_meta,
                        user_id_from_meta,
                        customer_email,
                        amount_kobo / 100 if amount_kobo is not None else 0,
                    )

                if payment is None:
                    return False, "Payment record not found"

                if payment.purpose == 'booking' and not (
                    PaymentService._amount_matches(payment, amount_kobo)
                ):
                    logger.error(
                        "Booking webhook amount mismatch for ref %s: "
                        "expected %s kobo, got %s",
                        payment.reference,
                        int(payment.amount * 100),
                        amount_kobo,
                    )
                    return False, "Amount mismatch"

                if payment.status != 'success':
                    now = timezone.now()
                    payment.status = 'success'
                    payment.paid_at = now
                    payment.verified_at = now
                    payment.save(update_fields=[
                        'status', 'paid_at', 'verified_at', 'updated_at',
                    ])
                    PaymentService._fulfill_payment(payment)

                return True, "Webhook processed successfully"
        except Exception as e:
            logger.exception("Webhook processing failed: %s", e)
            return False, f"Webhook processing failed: {str(e)}"

    # ── Fulfilment ───────────────────────────────────────────────────────────

    @staticmethod
    def _fulfill_payment(payment):
        if payment.purpose == 'booking' and payment.booking_id:
            return PaymentService._fulfill_booking_payment(payment)
        if payment.course_id and payment.user_id:
            PaymentService._enroll_user(payment.user, payment.course)
            return True
        return False

    @staticmethod
    def _fulfill_booking_payment(payment):
        """Credit a successful booking payment and confirm the booking."""
        with transaction.atomic():
            booking = (
                Booking.objects.select_for_update()
                .filter(pk=payment.booking_id)
                .first()
            )
            if booking is None:
                logger.error(
                    "Booking #%s not found for payment %s",
                    payment.booking_id, payment.reference,
                )
                return False

            if booking.status == 'cancelled':
                PaymentService._append_admin_note(
                    payment,
                    'Payment received for a cancelled booking; '
                    'refund may be required.',
                )
                logger.error(
                    "Payment %s received for cancelled booking #%s",
                    payment.reference, booking.id,
                )
                return False

            slot = booking.slot
            if slot:
                conflict = (
                    Booking.objects.filter(
                        slot=slot,
                        status__in=BookingService.ACTIVE_STATUSES,
                    )
                    .exclude(pk=booking.pk)
                    .exists()
                )
                if conflict:
                    PaymentService._append_admin_note(
                        payment,
                        'Payment received but the session is held by '
                        'another active booking; refund may be required.',
                    )
                    logger.error(
                        "Slot conflict fulfilling payment %s for booking #%s",
                        payment.reference, booking.id,
                    )
                    return False

            new_paid = booking.amount_paid + payment.amount
            if booking.total_amount and new_paid > booking.total_amount:
                overpaid_by = new_paid - booking.total_amount
                PaymentService._append_admin_note(
                    payment,
                    f'Overpayment of {overpaid_by} recorded; '
                    'refund may be required.',
                )
                new_paid = booking.total_amount

            became_confirmed = booking.status in (
                'pending_payment', 'pending_verification'
            )
            booking.amount_paid = new_paid
            if booking.total_amount and new_paid >= booking.total_amount:
                booking.payment_status = 'paid'
            else:
                booking.payment_status = 'deposit_paid'
            if became_confirmed:
                booking.status = 'confirmed'
            booking.save(update_fields=[
                'amount_paid', 'payment_status', 'status', 'updated_at',
            ])

            if slot and booking.status == 'confirmed':
                BookingService.mark_slot_booked(booking)

        if became_confirmed:
            # Send the confirmation (and calendar invite) once the payment has
            # been credited. Fall back to a synchronous send when Celery is
            # unavailable, mirroring the enrollment flow.
            try:
                from yoga_app.tasks import send_booking_confirmation_email

                try:
                    send_booking_confirmation_email.delay(booking.id)
                except Exception:
                    send_booking_confirmation_email(booking.id)
            except Exception as exc:  # pragma: no cover - email is best effort
                logger.warning(
                    "Booking confirmation email failed for #%s: %s",
                    booking.id, exc,
                )

        return True

    # ── Lookups and helpers ──────────────────────────────────────────────────

    @staticmethod
    def _find_payment(our_ref, paystack_ref, for_update=False):
        queryset = Payment.objects.all()
        if for_update:
            queryset = queryset.select_for_update()

        if our_ref:
            payment = queryset.filter(reference=our_ref).first()
            if payment:
                logger.info("Found Payment using our_reference: %s", our_ref)
                return payment

        if paystack_ref:
            payment = queryset.filter(reference=paystack_ref).first()
            if payment:
                logger.info("Found Payment using Paystack reference: %s", paystack_ref)
                return payment

        return None

    @staticmethod
    def _find_or_create_payment(our_ref, paystack_ref, course_id, user_id,
                                customer_email, amount_paid):
        payment = PaymentService._find_payment(our_ref, paystack_ref)
        if payment:
            return payment

        logger.info(
            "No existing Payment found. Creating fallback for ref: %s",
            paystack_ref,
        )
        course_obj = Course.objects.filter(id=course_id).first()
        user_obj = User.objects.filter(id=user_id).first()
        if not user_obj and customer_email:
            user_obj = User.objects.filter(email=customer_email).first()

        if user_obj and course_obj and paystack_ref:
            payment = Payment.objects.create(
                user=user_obj,
                course=course_obj,
                amount=amount_paid,
                reference=paystack_ref,
                purpose='course',
                method='paystack',
                status='success',
                paid_at=timezone.now(),
                verified_at=timezone.now(),
            )
            logger.info("Created fallback payment record: %s", paystack_ref)
            return payment

        logger.error(
            "Cannot create fallback payment — missing data. "
            "course_id=%s user_id=%s paystack_ref=%s",
            course_id, user_id, paystack_ref,
        )
        return None

    @staticmethod
    def _amount_matches(payment, amount_kobo):
        try:
            paid_kobo = int(amount_kobo)
        except (TypeError, ValueError):
            return False
        expected_kobo = int((payment.amount * 100).to_integral_value())
        return paid_kobo == expected_kobo

    @staticmethod
    def _append_admin_note(payment, note):
        existing = (payment.admin_note or '').strip()
        payment.admin_note = f"{existing}\n{note}".strip()
        payment.save(update_fields=['admin_note'])

    @staticmethod
    def _enroll_user(user, course):
        user_profile, created_profile = UserProfile.objects.get_or_create(user=user)
        if created_profile:
            logger.info("Created new UserProfile for user: %s", user.username)

        if not user_profile.enrolled_courses.filter(id=course.id).exists():
            user_profile.enrolled_courses.add(course)
            logger.info("Enrolled user %s in course: %s", user.username, course.title)
            # Send enrollment confirmation email — try async first, fall back to sync
            try:
                from yoga_app.tasks import send_enrollment_confirmation_email
                send_enrollment_confirmation_email.delay(user.id, course.id)
            except Exception:
                # Redis/Celery unavailable — send synchronously so email still goes out
                try:
                    from yoga_app.tasks import send_enrollment_confirmation_email
                    send_enrollment_confirmation_email(user.id, course.id)
                except Exception as e:
                    logger.warning("Enrollment email failed for user %s: %s", user.username, e)
        else:
            logger.debug("User %s already enrolled in course: %s", user.username, course.title)

    @staticmethod
    def verify_webhook_signature(request_body: str, signature: str) -> bool:
        """Verify Paystack webhook HMAC-SHA512 signature."""
        if not signature or not settings.PAYSTACK_SECRET_KEY:
            return False

        secret_key = settings.PAYSTACK_SECRET_KEY.encode('utf-8')
        computed_signature = hmac.new(
            secret_key,
            request_body.encode('utf-8'),
            hashlib.sha512
        ).hexdigest()

        return hmac.compare_digest(computed_signature, signature)
