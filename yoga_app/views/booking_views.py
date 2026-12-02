from django.conf import settings
from django.contrib import messages
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django_ratelimit.decorators import ratelimit

from yoga_app.forms import BookingForm, SlotBookingForm
from yoga_app.models import Booking, Consultant, ConsultantSlot
from yoga_app.services.booking_service import BookingService, SlotUnavailable
from yoga_app.services.payment_service import PaymentService
from yoga_app.tasks import send_booking_confirmation_email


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
    if confirmed_booking:
        confirmation_paid = confirmed_booking.is_fully_paid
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
    }
    return render(request, 'yoga_app/booking_page.html', context)
