"""RFC 5545 calendar invites for consultant bookings.

The site generates a small, self-contained ``VCALENDAR`` for each booking so
customers can add the session to Google Calendar, Outlook or Apple Calendar.
Times are emitted in UTC to avoid shipping a ``VTIMEZONE`` block; calendar
clients convert them to the viewer's local time.
"""
from datetime import datetime, time as dt_time, timedelta, timezone as dt_timezone

from django.conf import settings
from django.utils import timezone


PRODID = '-//Yoga Kailaasa//Bookings//EN'
DOMAIN = 'yogakailasa.com'


def _escape_text(value):
    """Escape a value for an iCalendar text property."""
    text = str(value or '')
    text = text.replace('\\', '\\\\')
    text = text.replace(';', '\\;')
    text = text.replace(',', '\\,')
    text = text.replace('\r\n', '\\n')
    text = text.replace('\n', '\\n')
    text = text.replace('\r', '\\n')
    return text


def _fold_line(line):
    """Fold a content line at 75 octets without splitting UTF-8 characters."""
    encoded = line.encode('utf-8')
    if len(encoded) <= 75:
        return line

    parts = []
    current = ''
    current_len = 0
    limit = 75
    for char in line:
        char_len = len(char.encode('utf-8'))
        if current_len + char_len > limit:
            parts.append(current)
            current = char
            current_len = char_len
            # Continuation lines start with a space, which counts as one octet.
            limit = 74
        else:
            current += char
            current_len += char_len
    if current:
        parts.append(current)
    return '\r\n '.join(parts)


def _utc_stamp(value):
    return value.astimezone(dt_timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def _session_window(booking):
    """Return ``(start, end)`` for a booking, falling back to its date bucket."""
    if booking.slot_id and booking.slot:
        start = booking.slot.start
        duration = booking.slot.duration_minutes or 60
    else:
        hours = {
            'Morning (8am-12pm)': 8,
            'Afternoon (12pm-4pm)': 12,
            'Evening (4pm-8pm)': 16,
        }
        hour = hours.get(booking.preferred_time, 8)
        start = timezone.make_aware(
            datetime.combine(booking.preferred_date, dt_time(hour=hour)),
            timezone.get_current_timezone(),
        )
        duration = 60
    return start, start + timedelta(minutes=duration)


def build_booking_ics(
    booking,
    *,
    manage_url='',
    method='PUBLISH',
    status='CONFIRMED',
    sequence=0,
):
    """Return a complete iCalendar document for ``booking`` as text."""
    start, end = _session_window(booking)
    consultant = booking.consultant.name if booking.consultant_id else ''
    summary = 'Yoga Kailaasa session'
    if consultant:
        summary = f'Yoga Kailaasa session with {consultant}'

    description_lines = [
        f'Booking reference: #{booking.id}',
        f'With: {consultant}' if consultant else '',
        f'Manage your booking: {manage_url}' if manage_url else '',
    ]
    description = '\n'.join(line for line in description_lines if line)

    location = 'Yoga Kailaasa'
    if booking.consultant_id and getattr(booking.consultant, 'specialty', ''):
        location = f'Yoga Kailaasa — {booking.consultant.specialty}'

    organizer = getattr(settings, 'DEFAULT_FROM_EMAIL', '') or ''
    lines = [
        'BEGIN:VCALENDAR',
        'VERSION:2.0',
        f'PRODID:{PRODID}',
        'CALSCALE:GREGORIAN',
        f'METHOD:{method}',
        'BEGIN:VEVENT',
        f'UID:booking-{booking.pk}@{DOMAIN}',
        f'DTSTAMP:{_utc_stamp(timezone.now())}',
        f'DTSTART:{_utc_stamp(start)}',
        f'DTEND:{_utc_stamp(end)}',
        f'SUMMARY:{_escape_text(summary)}',
        f'DESCRIPTION:{_escape_text(description)}',
        f'LOCATION:{_escape_text(location)}',
        f'STATUS:{status}',
        f'SEQUENCE:{int(sequence)}',
    ]
    if organizer:
        lines.append(
            f'ORGANIZER;CN=Yoga Kailaasa:mailto:{_escape_text(organizer)}'
        )
    lines.extend(['END:VEVENT', 'END:VCALENDAR'])

    return '\r\n'.join(_fold_line(line) for line in lines) + '\r\n'


def booking_ics_filename(booking):
    """A safe, predictable filename for the calendar attachment."""
    return f'yoga-kailaasa-booking-{booking.pk}.ics'
