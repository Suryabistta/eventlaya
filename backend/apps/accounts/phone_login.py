"""Sign in with a mobile number instead of an email (POST /api/auth/login/ with the number in `email`).

Mostly for gate staff the organizer added by mobile number (apps.accounts.team). Phone numbers are not unique, so
the password picks the account: the one active account with this number whose password matches. When several
match, the person has to use their email.
"""
from django.contrib.auth import get_user_model
from rest_framework.exceptions import AuthenticationFailed

from .team import normalize_mobile

User = get_user_model()


def login_email_for(identifier, password):
    """The account email to sign in with for [identifier], or [identifier] unchanged when it isn't a mobile number
    or no account matches (the normal "no active account" error then follows)."""
    phone = normalize_mobile(identifier) if identifier and '@' not in identifier else None
    if not phone or not password:
        return identifier
    candidates = [
        u for u in User.objects.filter(is_active=True, phone__endswith=phone[-4:])
        if normalize_mobile(u.phone) == phone
    ]
    matches = [u for u in candidates if u.check_password(password)]
    if len(matches) > 1:
        raise AuthenticationFailed('More than one account uses this mobile number. Sign in with your email instead.',
                                   code='phone_ambiguous')
    return matches[0].email if matches else identifier
