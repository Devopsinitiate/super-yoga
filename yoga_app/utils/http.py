"""Small HTTP helpers shared by token-authenticated views."""
from functools import wraps


def private_response(view_func):
    """Mark a response as private and unindexable.

    Booking management links, calendar downloads and payment proofs all carry
    sensitive personal data in the URL. They must not be cached by shared
    proxies or leaked through the ``Referer`` header when a customer clicks an
    outbound link.
    """

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        response = view_func(request, *args, **kwargs)
        response['Cache-Control'] = 'private, no-store'
        response['Referrer-Policy'] = 'no-referrer'
        response['X-Robots-Tag'] = 'noindex, nofollow'
        return response

    return _wrapped
