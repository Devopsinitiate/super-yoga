from django.shortcuts import render, redirect
from django.utils import timezone

from yoga_app.models import (
    Consultant, ConsultantSlot, Course, HighlightSession, Testimonial, YogaPose,
)


def _build_home_context(request):
    now = timezone.now()
    next_open_slot = (
        ConsultantSlot.objects.filter(
            status=ConsultantSlot.STATUS_OPEN,
            start__gte=now,
        )
        .select_related('consultant')
        .order_by('start')
        .first()
    )
    return {
        'yoga_poses': YogaPose.objects.all().order_by('?')[:3],
        'courses': Course.objects.order_by('-is_popular', 'price')[:3],
        'consultants': Consultant.objects.all().order_by('name')[:3],
        'testimonials': Testimonial.objects.filter(is_approved=True).order_by('-submitted_at')[:3],
        'highlight_sessions': HighlightSession.objects.filter(is_active=True)[:6],
        'next_open_slot': next_open_slot,
    }


def home_view(request):
    # Always render fresh: full-page caching would embed a stale CSP nonce in
    # cached HTML, breaking inline scripts on cache hits, and would also freeze
    # the randomized pose selection.
    return render(request, 'yoga_app/index.html', _build_home_context(request))


from .auth_views import (
    CustomLoginView,
    CustomLogoutView,
    register_view,
    verify_email_view,
    verify_email_pending_view,
    resend_verification_view,
    profile_update_view,
    delete_account_view,
)

from .course_views import (
    course_list_view,
    course_detail_view,
    course_content_view,
    submit_course_review_view,
    enroll_free_course_view,
    mark_course_complete_view,
    mark_lesson_complete_view,
)

from .content_views import (
    pose_list_view,
    pose_detail_view,
    breathing_list_view,
    breathing_technique_detail_view,
)

from .blog_views import (
    blog_list_view,
    blog_detail_view,
    add_blog_comment_view,
    toggle_blog_post_like,
    create_blog_post_view,
    edit_blog_post_view,
    my_blog_posts_view,
    delete_blog_post_view,
)

from .discussion_views import (
    course_discussion_list_view,
    discussion_topic_detail_view,
    edit_discussion_topic_view,
    delete_discussion_topic_view,
    edit_discussion_post_view,
    delete_discussion_post_view,
    toggle_topic_like,
    toggle_post_like,
)

from .payment_views import (
    initiate_payment_view,
    booking_payment_view,
    booking_bank_transfer_view,
    verify_payment_view,
    paystack_webhook_view,
)

from .user_views import (
    user_dashboard_view,
    get_notifications_api,
    mark_notification_read_view,
    all_notifications_view,
    request_report_view,
    download_certificate_view,
)

from .booking_views import (
    consultant_list_view,
    consultant_detail_view,
    booking_view,
    booking_manage_view,
    booking_ics_view,
)

from .feedback_views import (
    feedback_view,
    newsletter_subscribe_view,
    contact_view,
)

from .search_views import (
    global_search_view,
    global_search_suggestions_api,
    about_view,
    privacy_policy_view,
    terms_of_service_view,
)

from .wellness_views import (
    mudra_list_view,
    mudra_detail_view,
    meditation_list_view,
    meditation_detail_view,
    chakra_guide_view,
    daily_practice_view,
    log_practice_view,
    kriya_list_view,
    kriya_detail_view,
)

from .teacher_views import (
    teacher_dashboard_view,
    booking_detail_view,
    update_booking_status_view,
    teacher_payments_view,
    teacher_verify_payment_view,
    teacher_record_payment_view,
    payment_proof_download_view,
)

__all__ = [
    'home_view',
    'CustomLoginView',
    'CustomLogoutView',
    'register_view',
    'verify_email_view',
    'verify_email_pending_view',
    'resend_verification_view',
    'profile_update_view',
    'delete_account_view',
    'course_list_view',
    'course_detail_view',
    'course_content_view',
    'submit_course_review_view',
    'enroll_free_course_view',
    'mark_course_complete_view',
    'mark_lesson_complete_view',
    'pose_list_view',
    'pose_detail_view',
    'breathing_list_view',
    'breathing_technique_detail_view',
    'blog_list_view',
    'blog_detail_view',
    'add_blog_comment_view',
    'toggle_blog_post_like',
    'course_discussion_list_view',
    'discussion_topic_detail_view',
    'edit_discussion_topic_view',
    'delete_discussion_topic_view',
    'edit_discussion_post_view',
    'delete_discussion_post_view',
    'toggle_topic_like',
    'toggle_post_like',
    'initiate_payment_view',
    'booking_payment_view',
    'booking_bank_transfer_view',
    'verify_payment_view',
    'paystack_webhook_view',
    'user_dashboard_view',
    'get_notifications_api',
    'mark_notification_read_view',
    'all_notifications_view',
    'request_report_view',
    'consultant_list_view',
    'consultant_detail_view',
    'booking_view',
    'booking_manage_view',
    'booking_ics_view',
    'feedback_view',
    'newsletter_subscribe_view',
    'contact_view',
    'global_search_view',
    'global_search_suggestions_api',
    'about_view',
    'teacher_dashboard_view',
    'booking_detail_view',
    'update_booking_status_view',
    'teacher_payments_view',
    'teacher_verify_payment_view',
    'teacher_record_payment_view',
    'payment_proof_download_view',
]
