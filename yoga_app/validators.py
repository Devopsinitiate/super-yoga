from django.core.exceptions import ValidationError
from django.utils.deconstruct import deconstructible
import re


@deconstructible
class MaxFileSizeValidator:
    """Reject uploads larger than ``max_mb`` megabytes."""

    def __init__(self, max_mb=5):
        self.max_mb = max_mb

    def __call__(self, value):
        limit = self.max_mb * 1024 * 1024
        if value.size > limit:
            raise ValidationError(
                f"File must be {self.max_mb} MB or smaller."
            )

    def __eq__(self, other):
        return (
            isinstance(other, MaxFileSizeValidator)
            and self.max_mb == other.max_mb
        )


class PasswordComplexityValidator:
    def validate(self, password, user=None):
        if not re.search(r'[A-Z]', password):
            raise ValidationError('Password must contain at least one uppercase letter.')
        if not re.search(r'[a-z]', password):
            raise ValidationError('Password must contain at least one lowercase letter.')
        if not re.search(r'\d', password):
            raise ValidationError('Password must contain at least one digit.')
        if not re.search(r'[^A-Za-z0-9]', password):
            raise ValidationError('Password must contain at least one special character.')

    def get_help_text(self):
        return (
            "Your password must contain at least one uppercase letter, one lowercase letter, "
            "one digit, and one special character."
        )
