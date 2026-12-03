from django.conf import settings
from django.contrib import messages
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django_ratelimit.decorators import ratelimit

from yoga_app.forms import BookingForm, SlotBookingForm
from yoga_app.models import Booking, Consultant, ConsultantSlot
from yoga_app.services.booking_service import (
    BookingChangeNotAllowed, BookingService, SlotUnavailable,
)
from yoga_app.services.payment_service import PaymentService
from yoga_app.tasks import (
    send_booking_cancellation_email,
    send_booking_confirmation_email,
    send_booking_reschedule_email,
)
from yoga_app.utils.calendar import booking_ics_filename, build_booking_ics
from yoga_app.utils.http import private_response


def _slot_from_id(slot_id, open_only=True):
    """Look up a slot by an untrusted id without raising on bad input."""
    try:
        pk = int(slot_id)
    except (TypeError, ValueError):
        return None
    queryset = (
        BookingService.open_slots()
        if open_only
        else ConsultantSlot.objects.all().select_related('consultant')
    )
    return queryset.filter(pk=pk).first()


def consultant_list_view(request):
    consultants = Consultant.objects.all().order_by('name')

    query = request.GET.get('q')
    if query:
        consultants = consultants.filter(
            Q(name__icontains=query) |
            Q(specialty__icontains=query) |
            Q(bio__icontains=query)
        )

    context = {
        'consultants': consultants,
        'query': query,
    }
    return render(request, 'yoga_app/consultant_list.html', context)


def consultant_detail_view(request, consultant_id):
    consultant = get_object_or_404(Consultant, pk=consultant_id)
    context = {
        'consultant': consultant,
        'slots': BookingService.open_slots(consultant),
    }
    return render(request, 'yoga_app/consultant_detail.html', context)


@ratelimit(key='ip', rate='10/h', block=True)
def booking_view(request):
    confirmation_id = request.session.pop('booking_confirmation_id', None)
    confirmed_booking = (
        Booking.objects.select_related('slot', 'consultant')
        .filter(pk=confirmation_id)
        .first()
        if confirmation_id else None
    )
    confirmation_payment = None
    confirmation_paid = False
    confirmation_manage_url = None
    confirmation_calendar_url = None
    if confirmed_booking:
        confirmation_paid = confirmed_booking.is_fully_paid
        manage_token = BookingService.manage_token(confirmed_booking)
        confirmation_manage_url = reverse(
            'booking_manage', args=[manage_token]
        )
        if confirmed_booking.slot_id:
            confirmation_calendar_url = reverse(
                'booking_ics', args=[manage_token]
            )
        if confirmed_booking.slot:
            amount_due = PaymentService.booking_amount_due(confirmed_booking)
            if amount_due > 0:
                confirmation_payment = {
                    'token': BookingService.payment_token(confirmed_booking),
                    'amount_due': amount_due,
                    'kind': PaymentService.booking_payment_kind(
                        confirmed_booking
                    ),
                }
    consultants = Consultant.objects.filter(is_available=True).order_by('name')

    slot_id = request.POST.get('slot') or request.GET.get('slot')
    if slot_id:
        selected_slot = _slot_from_id(slot_id)

        if request.method == 'POST':
            form = SlotBookingForm(request.POST)
            if form.is_valid():
                slot = form.cleaned_data['slot']
                try:
                    booking = BookingService.create_slot_booking(
                        slot_id=slot.id,
                        full_name=form.cleaned_data['full_name'],
                        email=form.cleaned_data['email'],
                        phone_number=form.cleaned_data.get('phone_number') or '',
                        message=form.cleaned_data.get('message') or '',
                        payment_option=form.cleaned_data['payment_option'],
                        user=request.user,
                    )
                except SlotUnavailable as exc:
                    form.add_error('slot', str(exc))
                else:
                    # The confirmation panel is shown once on the next GET.
                    request.session['booking_confirmation_id'] = booking.id
                    messages.success(
                        request,
                        'Your session is reserved. Payment details are the '
                        'next step.',
                    )
                    return redirect('booking')

            # Keep the chosen slot visible if it was just taken by someone
            # else, so the visitor understands why the form failed.
            if selected_slot is None:
                selected_slot = _slot_from_id(slot_id, open_only=False)

            context = {
                'slot_form': form,
                'selected_slot': selected_slot,
                'is_slot_booking': True,
                'deposit_amount': (
                    BookingService.deposit_for(selected_slot.price)
                    if selected_slot else 0
                ),
                'deposit_percent': settings.BOOKING_DEPOSIT_PERCENT,
                'consultants': consultants,
                'confirmed_booking': confirmed_booking,
                'confirmation_payment': confirmation_payment,
                'confirmation_paid': confirmation_paid,
                'confirmation_manage_url': confirmation_manage_url,
                'confirmation_calendar_url': confirmation_calendar_url,
            }
            return render(request, 'yoga_app/booking_page.html', context)

        # GET with a slot id
        if selected_slot is None:
            messages.error(
                request,
                'That session is no longer available. Please choose another '
                'time or send a request.',
            )
        else:
            context = {
                'slot_form': SlotBookingForm(initial={'slot': selected_slot.id}),
                'selected_slot': selected_slot,
                'is_slot_booking': True,
                'deposit_amount': BookingService.deposit_for(selected_slot.price),
                'deposit_percent': settings.BOOKING_DEPOSIT_PERCENT,
                'consultants': consultants,
                'confirmed_booking': confirmed_booking,
                'confirmation_payment': confirmation_payment,
                'confirmation_paid': confirmation_paid,
                'confirmation_manage_url': confirmation_manage_url,
                'confirmation_calendar_url': confirmation_calendar_url,
            }
            return render(request, 'yoga_app/booking_page.html', context)

    # Free-form fallback (no slot selected or slot no longer available).
    if request.method == 'POST':
        form = BookingForm(request.POST)
        if form.is_valid():
            booking = form.save(commit=False)
            if request.user.is_authenticated:
                booking.user = request.user
            booking.save()
            try:
                send_booking_confirmation_email.delay(booking.id)
            except Exception:
                pass
            messages.success(
                request,
                'Your booking request has been submitted successfully! '
                'We will contact you shortly.',
            )
            return redirect('booking')
        messages.error(
            request,
            'There was an error with your booking. Please correct the errors '
            'below.',
        )
    else:
        form = BookingForm()

    context = {
        'form': form,
        'consultants': consultants,
        'confirmed_booking': confirmed_booking,
        'confirmation_payment': confirmation_payment,
        'confirmation_paid': confirmation_paid,
        'confirmation_manage_url': confirmation_manage_url,
        'confirmation_calendar_url': confirmation_calendar_url,
    }
    return render(request, 'yoga_app/booking_page.html', context)


# ── Customer booking management ──────────────────────────────────────────────

def _booking_manage_context(booking, token):
    can_change, change_message = BookingService.can_change_booking(booking)
    slots = (
        BookingService.open_slots(booking.consultant)
        if can_change else ConsultantSlot.objects.none()
    )
    return {
        'booking': booking,
        'token': token,
        'can_change': can_change,
        'change_message': change_message,
        'slots': slots,
        'session_start': BookingService.session_start(booking),
        'cancellation_hours': settings.BOOKING_CANCELLATION_HOURS,
    }


@ratelimit(key='ip', rate='30/h', block=True)
@private_response
def booking_manage_view(request, token):
    """Let a customer cancel or reschedule their booking with a signed link."""
    booking = BookingService.get_booking_by_manage_token(token)
    if booking is None:
        messages.error(request, 'This booking link is invalid or has expired.')
        return redirect('booking')

    if request.method == 'POST':
        action = request.POST.get('action')

        if action == 'cancel':
            reason = BookingService.clean_cancellation_reason(
                request.POST.get('reason', '')
            )
            try:
                BookingService.cancel_booking(
                    booking, by_customer=True, reason=reason
                )
            except BookingChangeNotAllowed as exc:
                messages.error(request, str(exc))
            else:
                try:
                    send_booking_cancellation_email.delay(booking.id, reason)
                except Exception:
                    pass
                messages.success(
                    request,
                    'Your booking has been cancelled. We have emailed you a '
                    'confirmation.',
                )
            return redirect('booking_manage', token=token)

        if action == 'reschedule':
            new_slot_id = request.POST.get('slot')
            try:
                BookingService.reschedule_booking(
                    booking, new_slot_id, by_customer=True
                )
            except (BookingChangeNotAllowed, SlotUnavailable) as exc:
                messages.error(request, str(exc))
            else:
                try:
                    send_booking_reschedule_email.delay(booking.id)
                except Exception:
                    pass
                messages.success(
                    request,
                    'Your session has been moved. We have emailed the new '
                    'details and calendar invite.',
                )
            return redirect('booking_manage', token=token)

        messages.error(request, 'Unknown booking action.')
        return redirect('booking_manage', token=token)

    context = _booking_manage_context(booking, token)
    return render(request, 'yoga_app/booking_manage.html', context)


@ratelimit(key='ip', rate='30/h', block=True)
@private_response
def booking_ics_view(request, token):
    """Download a customer's calendar invite using a signed link."""
    booking = BookingService.get_booking_by_manage_token(token)
    if booking is None or not booking.slot_id:
        raise Http404('Calendar invite not found.')

    manage_token = BookingService.manage_token(booking)
    manage_url = request.build_absolute_uri(
        reverse('booking_manage', args=[manage_token])
    )
    if booking.status == 'cancelled':
        content = build_booking_ics(
            booking,
            manage_url=manage_url,
            method='CANCEL',
            status='CANCELLED',
            sequence=1,
        )
    else:
        content = build_booking_ics(booking, manage_url=manage_url)
    response = HttpResponse(
        content, content_type='text/calendar; charset=utf-8'
    )
    response['Content-Disposition'] = (
        f'attachment; filename="{booking_ics_filename(booking)}"'
    )
    return response
