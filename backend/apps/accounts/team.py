"""Organizer's gate staff team (GET/POST /api/auth/team/, PATCH/DELETE /api/auth/team/<id>/).

Staff are onboarded by email or by mobile number. A mobile-only member gets a stand-in email on the reserved
`.invalid` domain (never shown, never mailed) and signs in with their mobile number (apps.accounts.phone_login).
When they have a Nepali mobile number, the sign-in details are texted to them (free for the organizer).

Two kinds of member:
- team member (long-term): `staff_access_until` is empty; they keep access until the organizer removes them.
- temporary (module temp_staff): `staff_access_until` is set, by default ~12 hours after their event ends. After it,
  they can't sign in and their sessions stop working (apps.accounts.authentication). Their scan history stays.
"""
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger(__name__)
User = get_user_model()

# Avoids look-alike characters so a temporary password is easy to read out or type.
_PASSWORD_ALPHABET = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789'
# Stand-in email for staff added by mobile number only (RFC 2606: .invalid never resolves, so nothing is ever sent)
PHONE_ONLY_EMAIL_DOMAIN = 'staff.eventlaya.invalid'
# Temporary staff keep access this long after their event ends (packing up, late check-outs)
ACCESS_GRACE = timedelta(hours=12)
# Invite / new-password texts per organizer per hour (the platform pays for them)
SMS_PER_HOUR = 30


def temporary_password(length=10):
    return ''.join(secrets.choice(_PASSWORD_ALPHABET) for _ in range(length))


def is_placeholder_email(email):
    return (email or '').lower().endswith('@' + PHONE_ONLY_EMAIL_DOMAIN)


def public_email(email):
    """The email to show: blank for mobile-only staff."""
    return '' if is_placeholder_email(email) else (email or '')


def member_label(user):
    return user.get_full_name() or public_email(user.email) or user.phone or user.username


def normalize_mobile(value):
    """10-digit Nepali mobile (98/97XXXXXXXX) or None."""
    from apps.voting.sms import normalize_nepal_mobile
    try:
        return normalize_nepal_mobile(value)
    except ValueError:
        return None


def placeholder_email(phone):
    base, i = f'{phone}@{PHONE_ONLY_EMAIL_DOMAIN}', 1
    email = base
    while User.objects.filter(email__iexact=email).exists():
        i += 1
        email = f'{phone}-{i}@{PHONE_ONLY_EMAIL_DOMAIN}'
    return email


def unique_username(email):
    local = email.split('@')[0]
    base = (f'staff{local}' if is_placeholder_email(email) else local)[:140] or 'staff'
    username, i = base, 1
    while User.objects.filter(username=username).exists():
        i += 1
        username = f'{base}{i}'
    return username


def default_access_until(event):
    return event.ends_at + ACCESS_GRACE


def create_staff_account(email, owner, first_name='', last_name='', phone='', password=None, access_until=None):
    """New gate staff account on [owner]'s team. [email] may be blank when [phone] is given.
    Returns (user, temporary_password or None)."""
    temp = None
    if not password:
        password = temp = temporary_password()
    email = email or placeholder_email(phone)
    user = User.objects.create_user(
        username=unique_username(email), email=email, password=password, role=User.Role.STAFF,
        first_name=first_name, last_name=last_name, phone=phone, team_owner=owner,
        staff_access_until=access_until,
    )
    return user, temp


def staff_with_phone(phone):
    """Staff accounts whose phone is this 10-digit mobile (stored in any format)."""
    candidates = User.objects.filter(role=User.Role.STAFF, phone__endswith=phone[-4:])
    return [u for u in candidates if normalize_mobile(u.phone) == phone]


def find_staff_identity(email, phone):
    """The existing account for an invite: by email when given, else a staff account with this mobile."""
    if email:
        return User.objects.filter(email__iexact=email).first()
    matches = staff_with_phone(phone) if phone else []
    return matches[0] if matches else None


# ---- SMS ----

def _site():
    return (getattr(settings, 'FRONTEND_URL', '') or 'https://eventlaya.com').split('://')[-1].rstrip('/')


def _org_name(owner):
    return ((owner.organization_name or owner.get_full_name() or 'Your organizer').strip())[:40]


def _sms_allowed(owner):
    key = f'staff-sms:{owner.id}:{timezone.now():%Y%m%d%H}'
    try:
        if cache.add(key, 1, 3600):
            return True
        return cache.incr(key) <= SMS_PER_HOUR
    except Exception:  # cache down: don't block the invite
        return True


def text_staff(user, owner, text):
    """Send [text] to the member's mobile. Returns True when the SMS provider accepted it."""
    from apps.voting.sms import SMSError, send_sms
    phone = normalize_mobile(user.phone)
    if not phone or not _sms_allowed(owner):
        return False
    try:
        send_sms(phone, text)
        return True
    except SMSError as e:
        logger.warning('Staff SMS to %s failed: %s', phone, e)
        return False


def send_invite_sms(user, owner, password):
    phone = normalize_mobile(user.phone)
    return bool(phone) and text_staff(user, owner, (
        f'{_org_name(owner)} added you as event staff on Eventlaya. Sign in on the Eventlaya app or {_site()}/login '
        f'with mobile {phone} and password {password}'
    ))


def send_password_sms(user, owner, password):
    phone = normalize_mobile(user.phone)
    return bool(phone) and text_staff(user, owner, (
        f'Your new Eventlaya staff password is {password}. Sign in with mobile {phone} on the Eventlaya app '
        f'or {_site()}/login'
    ))


# ---- Temporary access ----

class AccessError(Exception):
    def __init__(self, response):
        self.response = response


def _bad(message):
    return AccessError(Response({'error': message}, status=status.HTTP_400_BAD_REQUEST))


def parse_access_until(value):
    """ISO date-time from the client (local Nepal time when it has no offset), in the future."""
    when = parse_datetime(str(value)) if value else None
    if not when:
        raise _bad('Pick when their access ends.')
    if timezone.is_naive(when):
        when = timezone.make_aware(when)
    if when <= timezone.now():
        raise _bad('Pick a time in the future for their access to end.')
    return when


def requested_access(data, user, event=None):
    """From an invite body: None for a long-term team member, else when the temporary access ends.

    `access` is 'team' (default) or 'temporary'; `access_until` overrides the default (event end + 12 hours).
    Raises AccessError."""
    from .modules import disabled_response, module_enabled
    kind = (data.get('access') or 'team').strip().lower()
    if kind in ('team', 'long_term', 'permanent', ''):
        return None
    if kind not in ('temporary', 'event'):
        raise _bad("access must be 'team' or 'temporary'.")
    if not module_enabled('temp_staff', user):
        raise AccessError(disabled_response('temp_staff'))
    if data.get('access_until'):
        return parse_access_until(data.get('access_until'))
    if event is None:
        raise _bad('Pick the event they are helping with, or when their access ends.')
    until = default_access_until(event)
    if until <= timezone.now():
        raise _bad('This event has already ended. Pick when their access ends.')
    return until


def extend_for_event(user, event):
    """Temporary staff put on another event keep access until that one is over too. Returns True when extended."""
    if not user.staff_access_until:
        return False
    until = default_access_until(event)
    if until > user.staff_access_until:
        user.staff_access_until = until
        user.save(update_fields=['staff_access_until'])
        return True
    return False


# ---- API ----

def _can_manage_team(user):
    return user.role == User.Role.ORGANIZER or user.is_superadmin


def team_queryset(owner):
    """Staff on the organizer's team, plus anyone assigned to one of their events."""
    from apps.events.models import StaffGateAssignment
    assigned = StaffGateAssignment.objects.filter(event__organizer=owner).values('staff_id')
    return (
        User.objects.filter(role=User.Role.STAFF)
        .filter(Q(team_owner=owner) | Q(id__in=assigned))
        .distinct()
        .order_by('-is_active', 'first_name', 'email')
    )


def access_data(user):
    until = user.staff_access_until
    return {
        'access': 'temporary' if until else 'team',
        'access_until': until.isoformat() if until else None,
        'access_ended': user.staff_access_ended(),
    }


def member_data(user, owner):
    from apps.events.models import StaffGateAssignment
    assignments = (
        StaffGateAssignment.objects.filter(staff=user, event__organizer=owner)
        .select_related('event', 'gate')
        .order_by('event__start_date')
    )
    email = public_email(user.email)
    return {
        'id': str(user.id),
        'name': user.get_full_name() or email or user.phone or user.username,
        'first_name': user.first_name,
        'last_name': user.last_name,
        'email': email,
        'phone': user.phone,
        # What they type in the "Email or mobile number" box to sign in
        'sign_in_id': email or normalize_mobile(user.phone) or user.phone,
        'is_active': user.is_active,
        'date_joined': user.date_joined.isoformat(),
        'last_login': user.last_login.isoformat() if user.last_login else None,
        **access_data(user),
        'assignments': [
            {
                'id': str(a.id),
                'event_id': str(a.event_id),
                'event_title': a.event.title,
                'gate_id': str(a.gate_id) if a.gate_id else None,
                'gate_name': a.gate.name if a.gate_id else a.gate_name,
                'is_active': a.is_active,
            }
            for a in assignments
        ],
    }


def read_identity(data, email_key='email', phone_key='phone'):
    """(email, phone, error message) from an invite body. Either is enough; a bare number in the email box counts
    as the mobile. The phone is normalized to 10 digits when it is a Nepali mobile."""
    email = (data.get(email_key) or '').strip().lower()
    phone_raw = (data.get(phone_key) or '').strip()[:20]
    if email and '@' not in email:
        phone_raw, email = phone_raw or email, ''
    phone = normalize_mobile(phone_raw) if phone_raw else None
    if not email:
        if not phone_raw:
            return '', '', 'Enter their mobile number or email.'
        if not phone:
            return '', '', 'Enter a 10-digit mobile number starting with 98 or 97.'
    return email, phone or phone_raw, None


class TeamListView(APIView):
    """Organizer: list their gate staff team, or onboard a new member (by email or mobile number)."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if not _can_manage_team(request.user):
            return Response({'error': 'Only organizers can manage a team.'}, status=status.HTTP_403_FORBIDDEN)
        return Response([member_data(u, request.user) for u in team_queryset(request.user)])

    def post(self, request):
        from apps.events.models import Event, EventGate, StaffGateAssignment
        if not _can_manage_team(request.user):
            return Response({'error': 'Only organizers can manage a team.'}, status=status.HTTP_403_FORBIDDEN)

        email, phone, err = read_identity(request.data)
        if err:
            return Response({'error': err}, status=status.HTTP_400_BAD_REQUEST)
        if email and '.' not in email.split('@')[-1]:
            return Response({'error': 'Enter a valid email address.'}, status=status.HTTP_400_BAD_REQUEST)
        first_name = (request.data.get('first_name') or '').strip()[:150]
        last_name = (request.data.get('last_name') or '').strip()[:150]
        password = request.data.get('password') or ''
        if password and len(password) < 8:
            return Response({'error': 'Password must be at least 8 characters.'}, status=status.HTTP_400_BAD_REQUEST)

        # Optional: the event they help with (needed for "this event only" without an end date) and its gate
        event = gate = None
        event_id = request.data.get('event_id')
        if event_id:
            event = Event.objects.filter(id=event_id).first() if _is_uuid(event_id) else None
            if not event or not (request.user.is_superadmin or event.organizer_id == request.user.id):
                return Response({'error': 'Pick one of your events.'}, status=status.HTTP_400_BAD_REQUEST)
            gate_id = request.data.get('gate_id')
            if gate_id:
                gate = EventGate.objects.filter(event=event, id=gate_id).first() if _is_uuid(gate_id) else None
                if not gate:
                    return Response({'error': "That gate doesn't belong to this event."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            access_until = requested_access(request.data, request.user, event)
        except AccessError as e:
            return e.response

        who = email or phone
        existing = find_staff_identity(email, phone)
        if existing:
            if existing.role != User.Role.STAFF:
                return Response(
                    {'error': f'{who} is a {existing.get_role_display().lower()} account. Use a different email for staff.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if existing.team_owner_id and existing.team_owner_id != request.user.id:
                return Response({'error': f"{who} is already on another organizer's team."}, status=status.HTTP_400_BAD_REQUEST)
            if existing.team_owner_id == request.user.id:
                return Response({'error': f'{who} is already on your team.'}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            temp = None
            if existing:
                existing.team_owner = request.user
                existing.staff_access_until = access_until
                existing.save(update_fields=['team_owner', 'staff_access_until'])
                user, created = existing, False
            else:
                user, temp = create_staff_account(
                    email, request.user, first_name=first_name, last_name=last_name, phone=phone,
                    password=password or None, access_until=access_until,
                )
                created = True
            if event:
                StaffGateAssignment.objects.update_or_create(
                    staff=user, event=event,
                    defaults={'gate': gate, 'gate_name': gate.name if gate else 'Any gate', 'is_active': True},
                )
        sms_sent = send_invite_sms(user, request.user, temp or password) if created else False
        data = member_data(user, request.user)
        data.update({
            'message': f'{member_label(user)} added to your team',
            'temporary_password': temp,
            'created': created,
            'sms_sent': sms_sent,
        })
        return Response(data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class TeamMemberView(APIView):
    """Organizer: edit, deactivate/reactivate, reset the password of, change the access of, or remove a member."""
    permission_classes = [permissions.IsAuthenticated]

    def _member(self, request, member_id):
        if not _can_manage_team(request.user):
            return None, Response({'error': 'Only organizers can manage a team.'}, status=status.HTTP_403_FORBIDDEN)
        return get_object_or_404(team_queryset(request.user), id=member_id), None

    def patch(self, request, member_id):
        member, err = self._member(request, member_id)
        if err:
            return err
        fields = []
        for f, limit in (('first_name', 150), ('last_name', 150)):
            if f in request.data:
                setattr(member, f, (request.data.get(f) or '').strip()[:limit])
                fields.append(f)
        if 'phone' in request.data:
            raw = (request.data.get('phone') or '').strip()[:20]
            phone = normalize_mobile(raw) if raw else ''
            if is_placeholder_email(member.email) and not phone:
                return Response({'error': 'They sign in with their mobile number: enter a 10-digit mobile starting with 98 or 97.'},
                                status=status.HTTP_400_BAD_REQUEST)
            member.phone = phone or raw
            fields.append('phone')
        if 'is_active' in request.data:
            member.is_active = bool(request.data.get('is_active'))
            fields.append('is_active')
        # access: 'team' makes them a long-term member; 'temporary' + access_until sets (or extends) the end
        if 'access' in request.data or 'access_until' in request.data:
            if member.team_owner_id != request.user.id and not request.user.is_superadmin:
                return Response({'error': "They are on another organizer's team, so only that organizer can change their access."},
                                status=status.HTTP_403_FORBIDDEN)
            kind =(request.data.get('access') or ('temporary' if request.data.get('access_until') else 'team')).lower()
            if kind == 'team':
                member.staff_access_until = None
            else:
                from .modules import disabled_response, module_enabled
                if not module_enabled('temp_staff', request.user):
                    return disabled_response('temp_staff')
                try:
                    member.staff_access_until = parse_access_until(request.data.get('access_until'))
                except AccessError as e:
                    return e.response
            fields.append('staff_access_until')
        temp = None
        if request.data.get('reset_password'):
            temp = temporary_password()
            member.set_password(temp)
            fields.append('password')
        if fields:
            member.save(update_fields=fields)
        data = member_data(member, request.user)
        data['temporary_password'] = temp
        data['sms_sent'] = send_password_sms(member, request.user, temp) if temp else False
        return Response(data)

    def delete(self, request, member_id):
        from apps.events.models import StaffGateAssignment
        member, err = self._member(request, member_id)
        if err:
            return err
        with transaction.atomic():
            StaffGateAssignment.objects.filter(staff=member, event__organizer=request.user).delete()
            if member.team_owner_id == request.user.id:
                member.team_owner = None
            # Nobody else relies on this account any more, so stop it signing in.
            if not member.team_owner_id and not StaffGateAssignment.objects.filter(staff=member).exists():
                member.is_active = False
            member.save(update_fields=['team_owner', 'is_active'])
        return Response({'message': f'{member_label(member)} removed from your team'})


def _is_uuid(value):
    import uuid
    try:
        uuid.UUID(str(value))
        return True
    except ValueError:
        return False
