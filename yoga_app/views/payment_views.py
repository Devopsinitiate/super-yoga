import json
import logging
from django.conf import settings
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.http import JsonResponse
from django_ratelimit.decorators import ratelimit
from yoga_app.models import ConsultantSlot, Course, Payment
from yoga_app.forms import PaymentProofForm
from yoga_app.services import PaymentService
from yoga_app.services.booking_service import BookingService, SlotUnavailable

logger = logging.getLogger(__name__)


def _bank_transfer_context():
    """Bank details for manual transfers (overridable via environment)."""
    return {
        'bank_name': settings.COMPANY_BANK_NAME,
        'bank_account_name': settings.COMPANY_BANK_ACCOUNT_NAME,
        'bank_account_number': settings.COMPANY_BANK_ACCOUNT_NUMBER,
        'bank_transfer_hold_hours': settings.BOOKING_BANK_TRANSFER_HOLD_HOURS,
        'bank_details_configured': bool(
            settings.COMPANY_BANK_NAME
            and settings.COMPANY_BANK_ACCOUNT_NAME
            and settings.COMPANY_BANK_ACCOUNT_NUMBER
        ),
    }


@login_required
def initiate_payment_view(request, course_id):
    course = get_object_or_404(Course, id=course_id)

    if request.method != 'POST':
        messages.error(request, 'Invalid request method for payment initiation.')
        return redirect('home')

    # Block duplicate enrollment — redirect to course content if already enrolled
    from yoga_app.services import EnrollmentService
    if EnrollmentService.is_enrolled(request.user, course):
        messages.info(request, f"You are already enrolled in '{course.title}'.")
        return redirect('course_content_base', course_id=course.id)

    user_email = request.user.email
    if not user_email:
        user_email = f"{request.user.username}@example.com"
        messages.warning(
            request,
            "Your account has no email address. Please update your profile for accurate payment records."
        )

    payment_data = PaymentService.initiate_payment(request.user, course)

    context = {
        'course': course,
        'amount': payment_data['amount_kobo'],
        'email': payment_data['email'],
        'public_key': payment_data['public_key'],
        'metadata_json': payment_data['metadata_json'],
        'transaction_reference': payment_data['transaction_reference'],
    }
    return render(request, 'yoga_app/payment_initiate.html', context)


@ratelimit(key='ip', rate='20/h', block=True)
def booking_payment_view(request, token):
    """Show or start the Paystack checkout for a booked session."""
    booking = BookingService.get_booking_by_payment_token(token)
    if booking is None:
        messages.error(request, 'This payment link is invalid or has expired.')
        return redirect('booking')

    if booking.status == 'cancelled':
        messages.error(
            request,
            'This booking has been cancelled. Please choose another time.',
        )
        return redirect('booking')

    amount_due = PaymentService.booking_amount_due(booking)
    payment_kind = PaymentService.booking_payment_kind(booking)
    is_paid = booking.payment_status == 'paid' or amount_due <= 0

    if booking.status == 'pending_verification' and not is_paid:
        messages.info(
            request,
            'Your bank transfer is awaiting verification by our team.',
        )
        return redirect('booking_bank_transfer', token=token)

    hold_expired = bool(
        booking.slot
        and booking.status == 'pending_payment'
        and (
            booking.slot.status != ConsultantSlot.STATUS_HELD
            or not booking.slot.held_until
            or booking.slot.held_until <= timezone.now()
        )
    )

    if request.method == 'POST':
        if is_paid:
            messages.info(request, 'This booking is already paid in full.')
            return redirect('booking_payment', token=token)
        if hold_expired:
            messages.error(
                request,
                'The hold on this session has expired. Please book another '
                'time.',
            )
            return redirect('booking')

        payment_method = request.POST.get('method', 'paystack')
        if payment_method == 'bank_transfer':
            return redirect('booking_bank_transfer', token=token)

        try:
            payment_data = PaymentService.initiate_booking_payment(
                booking, user=request.user
            )
        except SlotUnavailable as exc:
            messages.error(request, str(exc))
            return redirect('booking')
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect('booking_payment', token=token)

        context = {
            'booking': booking,
            'token': token,
            'amount_due': amount_due,
            'payment_kind': payment_kind,
            'is_paid': False,
            'hold_expired': False,
            **_bank_transfer_context(),
            **payment_data,
        }
        return render(request, 'yoga_app/booking_payment.html', context)

    context = {
        'booking': booking,
        'token': token,
        'amount_due': amount_due,
        'payment_kind': payment_kind,
        'is_paid': is_paid,
        'hold_expired': hold_expired,
        **_bank_transfer_context(),
    }
    return render(request, 'yoga_app/booking_payment.html', context)


@ratelimit(key='ip', rate='20/h', block=True)
def booking_bank_transfer_view(request, token):
    """Show bank details and accept proof of a manual transfer."""
    booking = BookingService.get_booking_by_payment_token(token)
    if booking is None:
        messages.error(request, 'This payment link is invalid or has expired.')
        return redirect('booking')

    if booking.status == 'cancelled':
        messages.error(
            request,
            'This booking has been cancelled. Please choose another time.',
        )
        return redirect('booking')

    amount_due = PaymentService.booking_amount_due(booking)
    is_paid = booking.payment_status == 'paid' or amount_due <= 0
    if is_paid:
        messages.info(request, 'This booking is already paid in full.')
        return redirect('booking_payment', token=token)

    hold_expired = bool(
        booking.slot
        and booking.status in ('pending_payment', 'pending_verification')
        and (
            booking.slot.status != ConsultantSlot.STATUS_HELD
            or not booking.slot.held_until
            or booking.slot.held_until <= timezone.now()
        )
    )
    if hold_expired:
        messages.error(
            request,
            'The hold on this session has expired. Please book another time.',
        )
        return redirect('booking')

    try:
        transfer = PaymentService.initiate_booking_bank_transfer(
            booking, user=request.user
        )
    except SlotUnavailable as exc:
        messages.error(request, str(exc))
        return redirect('booking')
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect('booking_payment', token=token)

    payment = transfer['payment']
    form = PaymentProofForm()

    if request.method == 'POST':
        form = PaymentProofForm(request.POST, request.FILES)
        if form.is_valid():
            proof = form.save(commit=False)
            proof.payment = payment
            proof.save()
            PaymentService.mark_bank_transfer_submitted(payment)
            messages.success(
                request,
                'Proof of payment received. Our team will verify it shortly.',
            )
            return redirect('booking_bank_transfer', token=token)
        messages.error(request, 'Please correct the errors below.')

    context = {
        'booking': booking,
        'token': token,
        'payment': payment,
        'amount_due': amount_due,
        'payment_kind': PaymentService.booking_payment_kind(booking),
        'proof_form': form,
        'proofs': payment.proofs.all(),
        'submitted': payment.status == 'awaiting_verification',
        'deadline': booking.slot.held_until if booking.slot else None,
        **_bank_transfer_context(),
    }
    return render(request, 'yoga_app/booking_bank_transfer.html', context)


def verify_payment_view(request):
    if request.method != 'GET':
        messages.error(request, 'Invalid request for payment verification.')
        return redirect('home')

    reference = request.GET.get('reference')
    if not reference:
        messages.error(request, "Payment verification failed: no transaction reference provided.")
        return redirect('home')

    try:
        success, data = PaymentService.verify_payment(reference)
        payment = (
            Payment.objects.select_related('booking')
            .filter(reference=reference)
            .first()
        )
        if success:
            if payment and payment.purpose == 'booking' and payment.booking_id:
                booking = payment.booking
                if booking.status == 'confirmed':
                    request.session['booking_confirmation_id'] = booking.id
                    messages.success(
                        request,
                        'Payment successful! Your session is confirmed.',
                    )
                else:
                    messages.warning(
                        request,
                        'Payment received. Our team will contact you about '
                        'your booking.',
                    )
                return redirect('booking')

            messages.success(request, "Payment successful! Your enrollment is being processed.")
            return redirect('dashboard')
        else:
            gateway_response = data.get('gateway_response', 'No specific response.')
            messages.error(request, f"Payment failed: {gateway_response}. Please try again.")
            if payment and payment.purpose == 'booking' and payment.booking_id:
                return redirect('booking')
            return redirect('home')
    except Exception as e:
        logger.exception("Paystack verification failed for reference %s: %s", reference, e)
        messages.error(request, "Could not verify payment due to a network error. Please contact support.")
        return redirect('home')


@csrf_exempt
def paystack_webhook_view(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'Invalid method'}, status=405)

    paystack_signature = request.headers.get('x-paystack-signature', '')
    request_body = request.body.decode('utf-8')

    if not PaymentService.verify_webhook_signature(request_body, paystack_signature):
        logger.warning("Webhook rejected: invalid signature")
        return JsonResponse({'status': 'error', 'message': 'Invalid signature'}, status=400)

    try:
        event_data = json.loads(request_body)
    except json.JSONDecodeError:
        logger.warning("Webhook rejected: invalid JSON payload")
        return JsonResponse({'status': 'error', 'message': 'Invalid JSON'}, status=400)

    try:
        success, message = PaymentService.process_webhook(event_data)
        if not success:
            logger.info("Webhook event not processed: %s", message)
        # Always return 200 to Paystack to prevent retries on business-logic non-errors
        return JsonResponse({'status': 'success'})
    except Exception as e:
        logger.exception("Unexpected error processing webhook: %s", e)
        return JsonResponse({'status': 'error', 'message': 'Internal Server Error'}, status=500)
