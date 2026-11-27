from django.conf import settings

from .models import UserProfile


def get_company_identity() -> dict:
    """
    Return the registered company identity as a plain dict.

    Used by the `company_identity` context processor (web pages) and by the
    email helper (templates rendered outside a request), so the legal
    disclosure has a single source of truth.
    """
    return {
        'legal_name': getattr(settings, 'COMPANY_LEGAL_NAME', ''),
        'trade_name': getattr(settings, 'COMPANY_TRADE_NAME', 'Yoga Kailaasa'),
        'bn_number': getattr(settings, 'COMPANY_BN_NUMBER', ''),
        'address': getattr(settings, 'COMPANY_ADDRESS', ''),
        'email': getattr(settings, 'COMPANY_EMAIL', ''),
        'phone': getattr(settings, 'COMPANY_PHONE', ''),
        'tin': getattr(settings, 'COMPANY_TIN', ''),
        'vat_number': getattr(settings, 'COMPANY_VAT_NUMBER', ''),
    }


def company_identity(request):
    """
    Exposes the registered company identity to every template.

    Drives the legal footer, Privacy Policy and Terms pages from settings
    (override via .env) so the disclosure can change without touching code.
    """
    return {'company': get_company_identity()}


def user_profile_processor(request):
    """
    Adds user_profile to every template context.
    Uses request.user_profile set by UserProfileMiddleware when available,
    falling back to a DB query only if the middleware hasn't run.
    """
    if not request.user.is_authenticated:
        return {}

    # UserProfileMiddleware attaches this — avoids a second DB hit
    profile = getattr(request, 'user_profile', None)
    if profile is None:
        try:
            profile = UserProfile.objects.get(user=request.user)
        except UserProfile.DoesNotExist:
            profile = None

    return {'user_profile': profile}
