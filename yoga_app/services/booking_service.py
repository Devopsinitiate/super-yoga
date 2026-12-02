"""Booking availability and slot-hold logic.

Slots are claimed inside a transaction so two visitors cannot book the same
session. A claimed slot is *held* until the visitor pays; expired holds are
released by the ``release_expired_slot_holds`` management command, which is
designed to run as a PythonAnywhere scheduled task.
"""
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.core import signing
from django.db import IntegrityError, transaction
from django.utils import timezone

from yoga_app.models import Booking, ConsultantSlot


class SlotUnavailable(Exception):
    """Raised when a slot cannot be claimed because it is no longer open."""


class BookingService:
    """Helpers for open slots, booking creation and hold expiry."""

    EXPIRABLE_STATUSES = ('pending_payment', 'pending_verification')
    ACTIVE_STATUSES = (
        'pending', 'pending_payment', 'pending_verification',
        'confirmed', 'completed',
    )
    PAYMENT_TOKEN_SALT = 'yoga-app.booking-payment'
    PAYMENT_TOKEN_MAX_AGE = 60 * 60 * 24 * 30  # 30 days

    @staticmethod
    def open_slots(consultant=None):
        """Return bookable slots: active, open and in the future."""
        queryset = (
            ConsultantSlot.objects.filter(
                is_active=True,
                status=ConsultantSlot.STATUS_OPEN,
                start__gt=timezone.now(),
            )
            .select_related('consultant')
            .order_by('start')
        )
        if consultant is not None:
            queryset = queryset.filter(consultant=consultant)
        return queryset

    @staticmethod
    def deposit_for(total, percent=None):
        """Return the deposit due for ``total``, rounded to two decimals."""
        total = Decimal(total or 0)
        if total <= 0:
            return Decimal('0.00')
        if percent is None:
            percent = settings.BOOKING_DEPOSIT_PERCENT
        percent = Decimal(str(percent))
        return (total * percent / Decimal('100')).quantize(
            Decimal('0.01'), rounding=ROUND_HALF_UP
        )

    @staticmethod
    def time_bucket(start):
        """Map an exact start time onto the legacy preferred-time choices."""
        hour = timezone.localtime(start).hour
        if hour < 12:
            return Booking.TIME_CHOICES[0][0]
        if hour < 16:
            return Booking.TIME_CHOICES[1][0]
        return Booking.TIME_CHOICES[2][0]

    @classmethod
    def payment_token(cls, booking):
        """Return a signed, expiring token that authorises payment links."""
        return signing.dumps(
            {'booking_id': booking.pk},
            salt=cls.PAYMENT_TOKEN_SALT,
            compress=True,
        )

    @classmethod
    def get_booking_by_payment_token(cls, token):
        """Resolve a payment token to a booking, or ``None`` if invalid."""
        try:
            data = signing.loads(
                token,
                salt=cls.PAYMENT_TOKEN_SALT,
                max_age=cls.PAYMENT_TOKEN_MAX_AGE,
            )
        except (signing.BadSignature, signing.SignatureExpired):
            return None
        booking_id = data.get('booking_id') if isinstance(data, dict) else None
        if not booking_id:
            return None
        return (
            Booking.objects.select_related('slot', 'consultant')
            .filter(pk=booking_id)
            .first()
        )

    @classmethod
    def create_slot_booking(
        cls,
        *,
        slot_id,
        full_name,
        email,
        phone_number='',
        message='',
        payment_option='full',
        user=None,
        hold_hours=None,
    ):
        """Atomically claim a slot and create its pending-payment booking.

        ``hold_hours`` defaults to the bank-transfer window because the
        payment method is selected later in the checkout flow.
        """
        if payment_option not in dict(Booking.PAYMENT_OPTION_CHOICES):
            raise ValueError(f"Invalid payment option: {payment_option!r}")

        now = timezone.now()
        if hold_hours is None:
            hold_hours = settings.BOOKING_BANK_TRANSFER_HOLD_HOURS

        try:
            with transaction.atomic():
                slot = (
                    ConsultantSlot.objects.select_for_update()
                    .select_related('consultant')
                    .filter(pk=slot_id)
                    .first()
                )
                if (
                    slot is None
                    or not slot.is_active
                    or slot.status != ConsultantSlot.STATUS_OPEN
                    or slot.start <= now
                ):
                    raise SlotUnavailable(
                        'That session is no longer available. '
                        'Please choose another time.'
                    )

                slot.status = ConsultantSlot.STATUS_HELD
                slot.held_until = now + timedelta(hours=hold_hours)
                slot.save(update_fields=['status', 'held_until', 'updated_at'])

                local_start = timezone.localtime(slot.start)
                return Booking.objects.create(
                    user=user if getattr(user, 'is_authenticated', False) else None,
                    consultant=slot.consultant,
                    slot=slot,
                    full_name=full_name,
                    email=email,
                    phone_number=phone_number or None,
                    preferred_date=local_start.date(),
                    preferred_time=cls.time_bucket(slot.start),
                    status='pending_payment',
                    payment_option=payment_option,
                    payment_status='unpaid',
                    total_amount=slot.price,
                    deposit_amount=cls.deposit_for(slot.price),
                    message=message or '',
                )
        except IntegrityError as exc:
            # The partial unique constraint caught a concurrent booking.
            raise SlotUnavailable(
                'That session was just booked by someone else. '
                'Please choose another time.'
            ) from exc

    @classmethod
    def release_expired_holds(cls, now=None, dry_run=False):
        """Release held slots whose payment window has passed.

        Confirmed/completed bookings are never released; their slot is marked
        booked instead. Pending bookings on the slot are cancelled.
        """
        now = now or timezone.now()
        expired = ConsultantSlot.objects.filter(
            status=ConsultantSlot.STATUS_HELD,
            held_until__lt=now,
        )

        if dry_run:
            return {
                'slots_released': expired.count(),
                'bookings_cancelled': Booking.objects.filter(
                    slot__in=expired, status__in=cls.EXPIRABLE_STATUSES
                ).count(),
            }

        slots_released = 0
        bookings_cancelled = 0
        with transaction.atomic():
            locked = (
                ConsultantSlot.objects.select_for_update()
                .filter(status=ConsultantSlot.STATUS_HELD, held_until__lt=now)
            )
            for slot in locked:
                confirmed = Booking.objects.filter(
                    slot=slot, status__in=('confirmed', 'completed')
                ).exists()
                if confirmed:
                    slot.status = ConsultantSlot.STATUS_BOOKED
                    slot.held_until = None
                    slot.save(update_fields=['status', 'held_until', 'updated_at'])
                    continue

                bookings_cancelled += Booking.objects.filter(
                    slot=slot, status__in=cls.EXPIRABLE_STATUSES
                ).update(status='cancelled')
                slot.status = ConsultantSlot.STATUS_OPEN
                slot.held_until = None
                slot.save(update_fields=['status', 'held_until', 'updated_at'])
                slots_released += 1

        return {
            'slots_released': slots_released,
            'bookings_cancelled': bookings_cancelled,
        }

    @staticmethod
    def mark_slot_booked(booking):
        """Mark the booking's slot as permanently booked."""
        slot = booking.slot
        if slot is None:
            return False
        if slot.status == ConsultantSlot.STATUS_BOOKED and slot.held_until is None:
            return False
        slot.status = ConsultantSlot.STATUS_BOOKED
        slot.held_until = None
        slot.save(update_fields=['status', 'held_until', 'updated_at'])
        return True

    @staticmethod
    def release_slot_for_booking(booking):
        """Re-open the booking's slot when a booking is cancelled."""
        slot = booking.slot
        if slot is None:
            return False
        if slot.status not in (
            ConsultantSlot.STATUS_HELD, ConsultantSlot.STATUS_BOOKED
        ):
            return False
        slot.status = ConsultantSlot.STATUS_OPEN
        slot.held_until = None
        slot.save(update_fields=['status', 'held_until', 'updated_at'])
        return True
