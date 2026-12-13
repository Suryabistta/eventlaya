"""SMS through Aakash SMS (Nepal). Off until AAKASH_SMS_TOKEN is set on the server; then send_sms() sends.

Used for optional contestant notifications (apps.voting.notify). Failures are logged, never raised.
"""
import logging
import re

import requests
from django.conf import settings

logger = logging.getLogger(__name__)
AAKASH_URL = 'https://sms.aakashsms.com/sms/v3/send'


def sms_enabled():
    return bool(getattr(settings, 'AAKASH_SMS_TOKEN', ''))


def normalize(phone):
    """Nepali mobile numbers as 10 digits (98XXXXXXXX); None when it isn't one."""
    digits = re.sub(r'\D', '', phone or '')
    if digits.startswith('977'):
        digits = digits[3:]
    return digits if re.fullmatch(r'9[678]\d{8}', digits) else None


class SmsResult:
    """What happened to one SMS. Truthy when the provider accepted it; `reason` says why not."""
    __slots__ = ('ok', 'reason')

    def __init__(self, ok, reason=''):
        self.ok, self.reason = ok, reason

    def __bool__(self):
        return self.ok

    def __repr__(self):
        return f'SmsResult({self.ok}, {self.reason!r})'


def provider_reply(status_code, body):
    """Read an Aakash v3 reply. It can answer HTTP 200 and still refuse in the body:
    {"error": true, "message": "Not enough balance."}, or {"error": false, "data": {"valid": [], "invalid": [...]}}."""
    if status_code >= 400:
        msg = body.get('message') if isinstance(body, dict) else ''
        return SmsResult(False, (msg or f'Provider error (HTTP {status_code})')[:200])
    if not isinstance(body, dict):
        return SmsResult(False, 'Unexpected reply from the SMS provider')
    if body.get('error'):
        msg = body.get('message') or 'The SMS provider refused it'
        if 'balance' in msg.lower() or 'credit' in msg.lower():
            # Eventlaya's own provider account is empty: say so, so organizers don't think it's their credits
            logger.error('Aakash SMS account: %s', msg)
            return SmsResult(False, 'The SMS service is unavailable right now (not your credits). Try again later.')
        return SmsResult(False, msg[:200])
    data = body.get('data')
    if isinstance(data, dict) and 'valid' in data and not data.get('valid'):
        return SmsResult(False, 'The SMS provider rejected the number')
    return SmsResult(True)


def send_sms(phone, text):
    """Send one SMS. Returns an SmsResult (truthy when sent). Never raises."""
    to = normalize(phone)
    if not to:
        return SmsResult(False, 'Not a Nepali mobile number')
    if not sms_enabled():
        logger.info('SMS not sent (no AAKASH_SMS_TOKEN): %s', to)
        return SmsResult(False, 'SMS sending isn’t connected')
    try:
        r = requests.post(AAKASH_URL, data={'auth_token': settings.AAKASH_SMS_TOKEN, 'to': to, 'text': text[:600]}, timeout=10)
    except requests.RequestException as e:
        logger.warning('SMS to %s failed: %s', to, e)
        return SmsResult(False, 'Could not reach the SMS provider')
    try:
        body = r.json()
    except ValueError:
        body = None
    result = provider_reply(r.status_code, body)
    if not result:
        logger.warning('SMS to %s refused: %s', to, result.reason)
    return result


def send_application_sms(response, event):
    """Text an applicant when their application is received (Aakash SMS, Nepal). Async thread, never raises."""
    phone = getattr(response, 'submitter_phone', '')
    if not phone or not sms_enabled():
        return False
    to = normalize(phone)
    if not to:
        return False
    import threading
    from apps.events.sub_events import display_title
    title = display_title(event)
    name = (response.submitter_name or 'there').strip().split()[0]
    msg = f"Namaste {name}, your application for '{title}' has been received (App No: {response.number}). The festival team will review your submission."

    def run():
        send_sms(to, msg)

    threading.Thread(target=run, daemon=True).start()
    return True


def send_review_sms(response, event):
    """Text an applicant when their application is accepted or rejected. Async thread, never raises."""
    phone = getattr(response, 'submitter_phone', '')
    if not phone or not sms_enabled():
        return False
    to = normalize(phone)
    if not to:
        return False
    import threading
    from apps.events.sub_events import display_title
    title = display_title(event)
    name = (response.submitter_name or 'there').strip().split()[0]
    if response.review_status == 'accepted':
        msg = f"Namaste {name}, congratulations! Your application for '{title}' has been accepted. Check your email for details."
    elif response.review_status == 'rejected':
        msg = f"Namaste {name}, thank you for applying to '{title}'. We regret that your application was not selected this time."
    else:
        return False

    def run():
        send_sms(to, msg)

    threading.Thread(target=run, daemon=True).start()
    return True
