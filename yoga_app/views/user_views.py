import logging
from datetime import datetime, time as dt_time, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q, Sum
from django.http import JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django_ratelimit.decorators import ratelimit

from yoga_app.models import (
    Booking, Lesson, Notification, Payment, UserLessonCompletion, UserProfile,
)
from yoga_app.services import BookingService, NotificationService, ProgressService

logger = logging.getLogger(__name__)

ACTIVE_BOOKING_STATUSES = (
    'pending', 'pending_payment', 'pending_verification', 'confirmed',
)


def _profile_completion(profile):
    """Return the percentage of optional profile fields that are filled in."""
    values = [
        profile.profile_picture, profile.bio, profile.date_of_birth,
        profile.phone_number, profile.address, profile.city, profile.country,
    ]
    filled = sum(1 for value in values if value)
    return int((filled / len(values)) * 100)


def _learning_streak(user):
    """Count consecutive days with at least one completed lesson.

    A streak remains alive if the last completion was yesterday, so the
    dashboard does not reset before the user has had a chance to practice.
    """
    completion_dates = set(
        UserLessonCompletion.objects.filter(user=user)
        .values_list('completed_at__date', flat=True)
    )
    if not completion_dates:
        return 0

    cursor = timezone.localdate()
    if cursor not in completion_dates:
        cursor -= timedelta(days=1)

    streak = 0
    while cursor in completion_dates:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


def _booking_sort_key(booking):
    """Sort slot bookings and legacy free-form bookings on one timeline."""
    if booking.slot_id:
        return booking.slot.start
    return timezone.make_aware(
        datetime.combine(booking.preferred_date, dt_time.min),
        timezone.get_current_timezone(),
    )


def _attach_manage_urls(bookings):
    for booking in bookings:
        booking.manage_url = reverse(
            'booking_manage', args=[BookingService.manage_token(booking)]
        )
    return bookings


@login_required
def user_dashboard_view(request):
    dashboard_data = ProgressService.get_user_dashboard_data(request.user)
    user_profile = dashboard_data['user_profile']
    last_viewed_lesson = dashboard_data['last_viewed_lesson']

    payment_qs = Payment.objects.filter(user=request.user)
    payment_history = list(
        payment_qs.select_related('course', 'booking').order_by('-created_at')
    )
    total_invested = payment_qs.filter(status='success').aggregate(
        total=Sum('amount')
    )['total'] or 0

    recent_notifications = list(
        Notification.objects.filter(recipient=request.user)
        .select_related('sender').order_by('-created_at')[:5]
    )
    unread_notifications_count = Notification.objects.filter(
        recipient=request.user, read=False
    ).count()

    # Booking history and the next upcoming session. The dashboard shows the
    # five most recent records but counts every booking for the stat cards.
    booking_qs = Booking.objects.filter(user=request.user).select_related(
        'consultant', 'slot'
    )
    booking_history = list(booking_qs.order_by('-booked_at')[:5])
    total_bookings = booking_qs.count()

    now = timezone.now()
    today = timezone.localdate()
    upcoming_bookings = list(
        booking_qs.filter(status__in=ACTIVE_BOOKING_STATUSES).filter(
            Q(slot__start__gte=now)
            | Q(slot__isnull=True, preferred_date__gte=today)
        )
    )
    upcoming_bookings.sort(key=_booking_sort_key)
    next_booking = upcoming_bookings[0] if upcoming_bookings else None

    _attach_manage_urls(booking_history)
    if next_booking is not None:
        _attach_manage_urls([next_booking])

    recent_completions = list(
        UserLessonCompletion.objects.filter(user=request.user)
        .select_related('lesson__module__course').order_by('-completed_at')[:5]
    )
    completed_lesson_ids = list(
        UserLessonCompletion.objects.filter(user=request.user)
        .values_list('lesson_id', flat=True)
    )
    lessons_completed_count = len(completed_lesson_ids)
    minutes_practiced = (
        UserLessonCompletion.objects.filter(user=request.user)
        .aggregate(total=Sum('lesson__duration_minutes'))['total'] or 0
    )

    # Prefer the lesson the user last opened, otherwise offer the next
    # incomplete lesson in one of their enrolled courses.
    resume_lesson = last_viewed_lesson
    if resume_lesson is None:
        resume_lesson = (
            Lesson.objects.filter(
                module__course__in=user_profile.enrolled_courses.all()
            )
            .exclude(id__in=completed_lesson_ids)
            .select_related('module__course')
            .order_by('module__course_id', 'module__order', 'order')
            .first()
        )

    context = {
        'enrolled_courses_data': dashboard_data['enrolled_courses_data'],
        'user_profile': user_profile,
        'payment_history': payment_history,
        'last_viewed_lesson': last_viewed_lesson,
        'recent_notifications': recent_notifications,
        'unread_notifications_count': unread_notifications_count,
        'completed_courses_count': dashboard_data['completed_courses_count'],
        'booking_history': booking_history,
        'recent_completions': recent_completions,
        # Dashboard upgrade data
        'profile_completion': _profile_completion(user_profile),
        'learning_streak': _learning_streak(request.user),
        'lessons_completed_count': lessons_completed_count,
        'minutes_practiced': minutes_practiced,
        'total_invested': total_invested,
        'total_bookings': total_bookings,
        'upcoming_bookings_count': len(upcoming_bookings),
        'next_booking': next_booking,
        'resume_lesson': resume_lesson,
        'resume_is_last_viewed': last_viewed_lesson is not None,
    }
    return render(request, 'yoga_app/user_dashboard.html', context)


@login_required
@ratelimit(key='user', rate='30/m', block=True)
def get_notifications_api(request):
    notifications_data = NotificationService.get_notifications_for_api(request.user)
    return JsonResponse({'notifications': notifications_data})


@login_required
@ratelimit(key='user', rate='60/m', block=True)
def mark_notification_read_view(request, notification_id):
    if request.method == 'POST':
        try:
            success = NotificationService.mark_as_read(request.user, notification_id)
            if success:
                return JsonResponse({'status': 'success', 'message': 'Notification marked as read.'})
            return JsonResponse({'status': 'success', 'message': 'Notification already read or not found.'})
        except Exception as e:
            logger.exception("Failed to mark notification %s as read: %s", notification_id, e)
            return JsonResponse({'status': 'error', 'message': 'Failed to mark notification as read.'}, status=500)
    return JsonResponse({'status': 'error', 'message': 'Invalid request method.'}, status=400)


@login_required
def all_notifications_view(request):
    notifications = Notification.objects.filter(
        recipient=request.user
    ).select_related('sender').order_by('read', '-created_at')

    # Mark all unread as read on page load
    Notification.objects.filter(recipient=request.user, read=False).update(read=True)

    context = {'notifications': notifications}
    return render(request, 'yoga_app/all_notifications.html', context)


@login_required
@ratelimit(key='user', rate='5/h', block=True)
def request_report_view(request):
    from yoga_app.tasks import generate_report_task
    if request.method == 'POST':
        report_type = request.POST.get('report_type', 'progress')
        user_email = request.user.email
        if user_email:
            generate_report_task.delay(report_type, user_email)
            messages.success(
                request,
                f"Your {report_type} report is being generated and will be sent to {user_email}."
            )
        else:
            messages.error(request, "No email address found. Please update your profile.")
        return redirect('dashboard')
    return render(request, 'yoga_app/request_report.html')


@login_required
def download_certificate_view(request, course_id):
    """Generate and serve a PDF certificate for a completed course."""
    from django.http import HttpResponse, Http404
    from yoga_app.models import Course, UserCourseCompletion
    from yoga_app.utils.certificate import generate_certificate

    course = get_object_or_404(Course, id=course_id)

    # Must be enrolled and have completed the course
    if not UserCourseCompletion.objects.filter(user=request.user, course=course).exists():
        messages.error(request, "You have not completed this course yet.")
        return redirect('dashboard')

    pdf_bytes = generate_certificate(request.user, course)
    if not pdf_bytes:
        messages.error(request, "Certificate could not be generated. Please try again.")
        return redirect('dashboard')

    filename = f"certificate_{getattr(course, 'slug', course.id)}.pdf"
    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response
