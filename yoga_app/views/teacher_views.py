"""
Teacher / Staff booking management views.
Access restricted to users with is_staff=True.
"""
import logging
import os
from decimal import Decimal, InvalidOperation

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib import messages
from django.http import FileResponse, Http404, JsonResponse
from django.utils import timezone
from django.db.models import Q, Count

from yoga_app.models import Booking, Payment, PaymentProof
from yoga_app.services.booking_service import (
    BookingChangeNotAllowed, BookingService,
)
from yoga_app.services.payment_service import PaymentService
from yoga_app.tasks import (
    send_booking_cancellation_email,
    send_booking_confirmation_email,
)
from yoga_app.utils.http import private_response

logger = logging.getLogger(__name__)

# ── Access guard ──────────────────────────────────────────────────────────────

def is_staff(user):
    return user.is_authenticated and (user.is_staff or user.is_superuser)

staff_required = user_passes_test(is_staff, login_url='login')


# ── Dashboard ─────────────────────────────────────────────────────────────────

@login_required
@staff_required
def teacher_dashboard_view(request):
    """Main booking management dashboard for teachers/staff."""
    today = timezone.localdate()

    # Filters
    status_filter = request.GET.get('status', '')
    date_filter = request.GET.get('date', '')
    search = request.GET.get('q', '')

    bookings = Booking.objects.select_related(
        'user', 'consultant', 'slot'
    ).order_by('preferred_date', 'preferred_time')

    if status_filter:
        bookings = bookings.filter(status=status_filter)
    if date_filter:
        bookings = bookings.filter(preferred_date=date_filter)
    if search:
        bookings = bookings.filter(
            Q(full_name__icontains=search) |
            Q(email__icontains=search) |
            Q(phone_number__icontains=search) |
            Q(message__icontains=search)
        )

    # Stats
    pending_statuses = ['pending', 'pending_payment', 'pending_verification']
    stats = {
        'total': Booking.objects.count(),
        'pending': Booking.objects.filter(status__in=pending_statuses).count(),
        'confirmed': Booking.objects.filter(status='confirmed').count(),
        'today': Booking.objects.filter(preferred_date=today).count(),
        'upcoming': Booking.objects.filter(
            preferred_date__gte=today,
            status__in=BookingService.ACTIVE_STATUSES,
        ).count(),
    }

    context = {
        'bookings': bookings,
        'stats': stats,
        'status_filter': status_filter,
        'date_filter': date_filter,
        'search': search,
        'today': today,
        'status_choices': Booking.STATUS_CHOICES,
    }
    return render(request, 'yoga_app/teacher/dashboard.html', context)


# ── Booking detail / update ───────────────────────────────────────────────────

@login_required
@staff_required
def booking_detail_view(request, booking_id):
    """View and update a single booking."""
    booking = get_object_or_404(Booking, id=booking_id)

    if request.method == 'POST':
        new_status = request.POST.get('status')
        teacher_notes = request.POST.get('teacher_notes', '')

        if new_status in dict(Booking.STATUS_CHOICES):
            old_status = booking.status

            if new_status == 'cancelled' and old_status != 'cancelled':
                try:
                    booking = BookingService.cancel_booking(
                        booking,
                        by_customer=False,
                        reason='Cancelled by staff',
                    )
                except BookingChangeNotAllowed as exc:
                    messages.error(request, str(exc))
                    return redirect(
                        'teacher_booking_detail', booking_id=booking.id
                    )
                try:
                    send_booking_cancellation_email.delay(
                        booking.id, 'Cancelled by staff'
                    )
                except Exception:
                    pass
            else:
                booking.status = new_status
                booking.save(update_fields=['status', 'updated_at'])
                if new_status in ('confirmed', 'completed'):
                    BookingService.mark_slot_booked(booking)
                    if new_status == 'confirmed' and old_status != 'confirmed':
                        try:
                            send_booking_confirmation_email.delay(booking.id)
                        except Exception:
                            pass

            booking.teacher_notes = teacher_notes
            booking.save(update_fields=['teacher_notes', 'updated_at'])
            logger.info(
                "Booking #%s status changed from %s to %s by %s",
                booking.id, old_status, new_status, request.user.username
            )
            messages.success(request, f"Booking #{booking.id} updated to '{booking.get_status_display()}'.")
        else:
            messages.error(request, "Invalid status.")

        return redirect('teacher_booking_detail', booking_id=booking.id)

    context = {
        'booking': booking,
        'status_choices': Booking.STATUS_CHOICES,
        'payments': (
            booking.payments
            .select_related('user', 'verified_by')
            .prefetch_related('proofs')
        ),
    }
    return render(request, 'yoga_app/teacher/booking_detail.html', context)


# ── Quick status update (AJAX) ────────────────────────────────────────────────

@login_required
@staff_required
def update_booking_status_view(request, booking_id):
    """AJAX endpoint to update booking status inline from the dashboard."""
    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed'}, status=405)

    booking = get_object_or_404(Booking, id=booking_id)
    new_status = request.POST.get('status')

    if new_status not in dict(Booking.STATUS_CHOICES):
        return JsonResponse({'error': 'Invalid status'}, status=400)

    old_status = booking.status
    if new_status == 'cancelled' and old_status != 'cancelled':
        try:
            booking = BookingService.cancel_booking(
                booking, by_customer=False, reason='Cancelled by staff'
            )
        except BookingChangeNotAllowed as exc:
            return JsonResponse({'error': str(exc)}, status=400)
        try:
            send_booking_cancellation_email.delay(
                booking.id, 'Cancelled by staff'
            )
        except Exception:
            pass
    else:
        booking.status = new_status
        booking.save(update_fields=['status', 'updated_at'])
        if new_status in ('confirmed', 'completed'):
            BookingService.mark_slot_booked(booking)
            if new_status == 'confirmed' and old_status != 'confirmed':
                try:
                    send_booking_confirmation_email.delay(booking.id)
                except Exception:
                    pass
    logger.info("Booking #%s quick-updated to %s by %s", booking.id, new_status, request.user.username)

    return JsonResponse({
        'success': True,
        'status': booking.status,
        'status_display': booking.get_status_display(),
    })


# ── Payment verification ──────────────────────────────────────────────────────

@login_required
@staff_required
def teacher_payments_view(request):
    """Review bank transfers that are waiting for staff verification."""
    pending = (
        Payment.objects.filter(
            method='bank_transfer',
            status='awaiting_verification',
        )
        .select_related('booking', 'user')
        .prefetch_related('proofs')
        .order_by('created_at')
    )
    recent = (
        Payment.objects.filter(method='bank_transfer')
        .exclude(status='awaiting_verification')
        .select_related('booking', 'user')
        .order_by('-created_at')[:25]
    )
    context = {
        'pending_payments': pending,
        'recent_payments': recent,
        'pending_count': pending.count(),
    }
    return render(request, 'yoga_app/teacher/payments.html', context)


@login_required
@staff_required
def teacher_verify_payment_view(request, payment_id):
    """Verify or reject a submitted bank transfer."""
    if request.method != 'POST':
        messages.error(request, 'Invalid request method.')
        return redirect('teacher_payments')

    payment = get_object_or_404(
        Payment, id=payment_id, method='bank_transfer'
    )
    action = request.POST.get('action')
    note = request.POST.get('note', '').strip()

    try:
        if action == 'verify':
            PaymentService.verify_bank_transfer(
                payment, request.user, note=note
            )
            messages.success(
                request,
                f'Payment {payment.reference} verified and booking updated.',
            )
        elif action == 'reject':
            PaymentService.reject_bank_transfer(
                payment, request.user, note=note
            )
            messages.warning(
                request,
                f'Payment {payment.reference} rejected. The visitor can retry.',
            )
        else:
            messages.error(request, 'Unknown verification action.')
    except ValueError as exc:
        messages.error(request, str(exc))
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception(
            "Payment verification failed for %s: %s", payment_id, exc
        )
        messages.error(request, 'Could not update this payment.')

    if (
        request.POST.get('redirect_to') == 'booking'
        and payment.booking_id
    ):
        return redirect(
            'teacher_booking_detail', booking_id=payment.booking_id
        )
    return redirect('teacher_payments')


@login_required
@staff_required
def teacher_record_payment_view(request, booking_id):
    """Record a cash or offline payment staff received for a booking."""
    if request.method != 'POST':
        messages.error(request, 'Invalid request method.')
        return redirect('teacher_booking_detail', booking_id=booking_id)

    booking = get_object_or_404(Booking, id=booking_id)
    raw_amount = request.POST.get('amount', '').strip()
    note = request.POST.get('note', '').strip()
    method = request.POST.get('method', 'manual')

    try:
        amount = Decimal(raw_amount)
    except (InvalidOperation, ValueError):
        messages.error(request, 'Enter a valid payment amount.')
        return redirect('teacher_booking_detail', booking_id=booking.id)

    try:
        payment = PaymentService.record_offline_payment(
            booking, amount, request.user, method=method, note=note
        )
    except ValueError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(
            request,
            f'Recorded {amount} against booking #{booking.id} '
            f'({payment.get_method_display()}).',
        )
    return redirect('teacher_booking_detail', booking_id=booking.id)


@login_required
@staff_required
@private_response
def payment_proof_download_view(request, proof_id):
    """Stream a private payment proof to an authenticated staff member."""
    proof = get_object_or_404(PaymentProof, id=proof_id)
    if not proof.file:
        raise Http404('No file attached.')

    try:
        return FileResponse(
            proof.file.open('rb'),
            as_attachment=True,
            filename=os.path.basename(proof.file.name),
        )
    except FileNotFoundError as exc:
        raise Http404('Proof file is missing.') from exc
