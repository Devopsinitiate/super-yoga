"""Booking availability and slot-hold logic.

Slots are claimed inside a transaction so two visitors cannot book the same
session. A claimed slot is *held* until the visitor pays; expired holds are
released by the ``release_expired_slot_holds`` management command, which is
designed to run as a PythonAnywhere scheduled task.
"""
from datetime import datetime, time as dt_time, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.core import signing
from django.db import IntegrityError, transaction
from django.utils import timezone

from yoga_app.models import Booking, ConsultantSlot, Payment


class SlotUnavailable(Exception):
    """Raised when a slot cannot be claimed because it is no longer open."""


class BookingChangeNotAllowed(Exception):
    """Raised when a booking cannot be cancelled or rescheduled."""


class BookingService:
    """Helpers for open slots, booking creation and hold expiry."""

    EXPIRABLE_STATUSES = ('pending_payment', 'pending_verification')
    ACTIVE_STATUSES = (
        'pending', 'pending_payment', 'pending_verification',
        'confirmed', 'completed',
    )
    PAYMENT_TOKEN_SALT = 'yoga-app.booking-payment'
    PAYMENT_TOKEN_MAX_AGE = 60 * 60 * 24 * 30  # 30 days
    MANAGE_TOKEN_SALT = 'yoga-app.booking-manage'
    MANAGE_TOKEN_MAX_AGE = 60 * 60 * 24 * 90  # 90 days
    MAX_CANCELLATION_REASON_LENGTH = 500

    @classmethod
    def clean_cancellation_reason(cls, reason):
        """Normalise and cap a customer-supplied cancellation reason."""
        reason = (reason or '').strip()
        if len(reason) > cls.MAX_CANCELLATION_REASON_LENGTH:
            return reason[: cls.MAX_CANCELLATION_REASON_LENGTH].rstrip()
        return reason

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
    def manage_token(cls, booking):
        """Return a signed, expiring token for the customer management page."""
        return signing.dumps(
            {'booking_id': booking.pk},
            salt=cls.MANAGE_TOKEN_SALT,
            compress=True,
        )

    @classmethod
    def get_booking_by_manage_token(cls, token):
        """Resolve a management token to a booking, or ``None`` if invalid."""
        try:
            data = signing.loads(
                token,
                salt=cls.MANAGE_TOKEN_SALT,
                max_age=cls.MANAGE_TOKEN_MAX_AGE,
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

    # ── Customer lifecycle: reminders, cancellation and rescheduling ─────────

    @staticmethod
    def session_start(booking):
        """Return the best-known start time for a booking.

        Slot bookings have an exact time. Free-form requests only have a date
        and a time bucket, so the start of that bucket is used for policy
        checks and calendar invites.
        """
        if booking.slot_id and booking.slot:
            return booking.slot.start
        if not booking.preferred_date:
            return None
        hours = {
            'Morning (8am-12pm)': 8,
            'Afternoon (12pm-4pm)': 12,
            'Evening (4pm-8pm)': 16,
        }
        hour = hours.get(booking.preferred_time, 8)
        naive = datetime.combine(booking.preferred_date, dt_time(hour=hour))
        return timezone.make_aware(naive, timezone.get_current_timezone())

    @classmethod
    def can_change_booking(cls, booking, now=None):
        """Return ``(allowed, reason)`` for a customer cancel/reschedule."""
        now = now or timezone.now()
        if booking.status == 'cancelled':
            return False, 'This booking has already been cancelled.'
        if booking.status == 'completed':
            return False, 'Completed sessions cannot be changed.'
        if booking.status not in cls.ACTIVE_STATUSES:
            return False, 'This booking cannot be changed.'

        start = cls.session_start(booking)
        if start is None:
            return False, 'This booking has no session time to change.'
        if start <= now:
            return False, 'This session has already started.'

        cutoff = start - timedelta(hours=settings.BOOKING_CANCELLATION_HOURS)
        if now >= cutoff:
            return False, (
                'Changes are closed within '
                f'{settings.BOOKING_CANCELLATION_HOURS} hours of the session. '
                'Please contact us directly.'
            )
        return True, ''

    @classmethod
    def cancel_booking(cls, booking, *, by_customer=True, reason='', now=None):
        """Cancel a booking and release its slot.

        Cancelling is idempotent: cancelling an already-cancelled booking
        returns it unchanged. Open payment attempts are closed so they cannot
        be fulfilled after the session is released.
        """
        now = now or timezone.now()
        reason = cls.clean_cancellation_reason(reason)
        with transaction.atomic():
            booking = (
                Booking.objects.select_for_update()
                .get(pk=booking.pk)
            )
            if booking.status == 'cancelled':
                return booking
            if by_customer:
                allowed, message = cls.can_change_booking(booking, now=now)
                if not allowed:
                    raise BookingChangeNotAllowed(message)
            elif booking.status == 'completed':
                raise BookingChangeNotAllowed(
                    'Completed sessions cannot be cancelled.'
                )

            slot = None
            if booking.slot_id:
                slot = (
                    ConsultantSlot.objects.select_for_update()
                    .filter(pk=booking.slot_id)
                    .first()
                )

            booking.status = 'cancelled'
            booking.reminder_sent_at = None
            booking.save(update_fields=[
                'status', 'reminder_sent_at', 'updated_at',
            ])

            if slot is not None:
                slot.status = ConsultantSlot.STATUS_OPEN
                slot.held_until = None
                slot.save(update_fields=[
                    'status', 'held_until', 'updated_at',
                ])

            note = 'Booking cancelled'
            if reason:
                note = f'Booking cancelled: {reason}'
            for payment in Payment.objects.select_for_update().filter(
                booking=booking,
                status__in=('pending', 'awaiting_verification'),
            ):
                payment.status = 'failed'
                payment.admin_note = (
                    f'{payment.admin_note}\n{note}'.strip()
                    if payment.admin_note else note
                )
                payment.save(update_fields=[
                    'status', 'admin_note', 'updated_at',
                ])
        return booking

    @classmethod
    def reschedule_booking(
        cls, booking, new_slot_id, *, by_customer=True, now=None
    ):
        """Move a booking to another open slot, releasing the old one.

        Confirmed or partially-paid bookings keep their paid status and the new
        slot is marked booked. Pending bookings keep the slot held for the
        normal bank-transfer window so the customer can still pay.
        """
        now = now or timezone.now()
        try:
            new_slot_pk = int(new_slot_id)
        except (TypeError, ValueError) as exc:
            raise SlotUnavailable(
                'That session is no longer available. Please choose another '
                'time.'
            ) from exc

        try:
            with transaction.atomic():
                booking = (
                    Booking.objects.select_for_update()
                    .get(pk=booking.pk)
                )
                if booking.status in ('cancelled', 'completed'):
                    raise BookingChangeNotAllowed(
                        'This booking cannot be rescheduled.'
                    )
                if by_customer:
                    allowed, message = cls.can_change_booking(booking, now=now)
                    if not allowed:
                        raise BookingChangeNotAllowed(message)

                if str(new_slot_pk) == str(booking.slot_id):
                    raise BookingChangeNotAllowed(
                        'This is already your booked time.'
                    )

                new_slot = (
                    ConsultantSlot.objects.select_for_update()
                    .select_related('consultant')
                    .filter(pk=new_slot_pk)
                    .first()
                )
                if (
                    new_slot is None
                    or not new_slot.is_active
                    or new_slot.status != ConsultantSlot.STATUS_OPEN
                    or new_slot.start <= now
                ):
                    raise SlotUnavailable(
                        'That session is no longer available. '
                        'Please choose another time.'
                    )
                if (
                    booking.consultant_id
                    and new_slot.consultant_id != booking.consultant_id
                ):
                    raise SlotUnavailable(
                        'Please choose a session with the same consultant.'
                    )

                old_slot = None
                if booking.slot_id:
                    old_slot = (
                        ConsultantSlot.objects.select_for_update()
                        .filter(pk=booking.slot_id)
                        .first()
                    )

                keep_paid = booking.status == 'confirmed' or (
                    booking.payment_status in ('deposit_paid', 'paid')
                )
                if keep_paid:
                    new_slot.status = ConsultantSlot.STATUS_BOOKED
                    new_slot.held_until = None
                else:
                    new_slot.status = ConsultantSlot.STATUS_HELD
                    new_slot.held_until = now + timedelta(
                        hours=settings.BOOKING_BANK_TRANSFER_HOLD_HOURS
                    )
                new_slot.save(update_fields=[
                    'status', 'held_until', 'updated_at',
                ])

                if old_slot is not None:
                    old_slot.status = ConsultantSlot.STATUS_OPEN
                    old_slot.held_until = None
                    old_slot.save(update_fields=[
                        'status', 'held_until', 'updated_at',
                    ])

                local_start = timezone.localtime(new_slot.start)
                booking.slot = new_slot
                booking.consultant = new_slot.consultant
                booking.preferred_date = local_start.date()
                booking.preferred_time = cls.time_bucket(new_slot.start)
                booking.reminder_sent_at = None
                if keep_paid and booking.status != 'completed':
                    booking.status = 'confirmed'
                booking.save(update_fields=[
                    'slot', 'consultant', 'preferred_date', 'preferred_time',
                    'reminder_sent_at', 'status', 'updated_at',
                ])
        except IntegrityError as exc:
            raise SlotUnavailable(
                'That session was just booked by someone else. '
                'Please choose another time.'
            ) from exc
        return booking

    @classmethod
    def reminder_candidates(cls, now=None, hours=None):
        """Confirmed slot bookings starting inside the reminder window."""
        now = now or timezone.now()
        if hours is None:
            hours = settings.BOOKING_REMINDER_HOURS
        until = now + timedelta(hours=hours)
        return (
            Booking.objects.filter(
                status='confirmed',
                reminder_sent_at__isnull=True,
                slot__isnull=False,
                slot__start__gt=now,
                slot__start__lte=until,
            )
            .select_related('slot', 'consultant', 'user')
            .order_by('slot__start')
        )

    @staticmethod
    def mark_reminder_sent(booking, now=None):
        """Atomically claim the reminder slot for a booking.

        Returns ``True`` only for the caller that won the claim, which keeps
        overlapping scheduled runs from sending duplicate reminders.
        """
        return Booking.objects.filter(
            pk=booking.pk,
            reminder_sent_at__isnull=True,
        ).update(reminder_sent_at=now or timezone.now()) == 1
