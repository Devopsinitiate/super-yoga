"""Private file storage for sensitive uploads.

Payment proofs must never be served from the public ``MEDIA_ROOT``. They are
stored under ``PRIVATE_MEDIA_ROOT`` and are only reachable through a
staff-only view (added with the bank-transfer flow).
"""
import os

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.functional import cached_property


class PrivateMediaStorage(FileSystemStorage):
    """FileSystemStorage rooted outside the public media directory.

    The location is resolved from ``settings.PRIVATE_MEDIA_ROOT`` on every
    access, so ``override_settings(PRIVATE_MEDIA_ROOT=...)`` works in tests
    even though Django instantiates the field storage at import time.
    """

    def __init__(self, **kwargs):
        kwargs.setdefault('base_url', None)
        super().__init__(**kwargs)

    @cached_property
    def base_location(self):
        return os.path.abspath(
            self._value_or_setting(self._location, settings.PRIVATE_MEDIA_ROOT)
        )

    @cached_property
    def base_url(self):
        # Private files have no public URL; they are streamed by a view.
        return self._base_url

    def _clear_cached_properties(self, setting, **kwargs):
        if setting == 'PRIVATE_MEDIA_ROOT':
            self.__dict__.pop('base_location', None)
            self.__dict__.pop('location', None)
        super()._clear_cached_properties(setting, **kwargs)


def private_media_storage():
    """Callable storage factory so tests can override PRIVATE_MEDIA_ROOT."""
    return PrivateMediaStorage()
