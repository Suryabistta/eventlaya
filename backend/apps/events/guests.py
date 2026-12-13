"""Guest management (module `guest_management`, docs/plan-2026-11-guest-management.md).

PATCH /api/events/<id>/guests/<ticket id>/        {tags, note}: guest tags (VIP, Press...) and a host note
GET   /api/events/<id>/arrivals/                   latest first check-ins (live feed on the dashboard)
GET   /api/events/<id>/guest-messages/             messages sent to guests
POST  /api/events/<id>/guest-messages/             {subject, body, audience, sms?}: email (+ app push, + SMS) to guests
GET   /api/events/<id>/guest-messages/<msg id>/deliveries/?status=   who was texted: sent / failed (reason) / no number
Arrival alerts (`notify_arrival`) and reminders (`send_due_reminders`) run from the gate scan and a scheduled job.
"""
import logging
import re
from datetime import timedelta

from django.core.mail import get_connection, EmailMultiAlternatives
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Event, EventTicket, GuestMessage, MessageDelivery
from .views import can_manage_event, can_operate_event

logger = logging.getLogger(__name__)

MAX_TAGS = 8
MESSAGES_PER_HOUR = 5
VIP_TAGS = ['VIP', 'Speaker', 'Press', 'Sponsor', 'Performer', 'Staff guest']


def _event_or_error(request, pk, staff_ok=False):
    event = get_object_or_404(Event.objects.select_related('organizer'), pk=pk)
    allowed = can_operate_event(request.user, event) if staff_ok else can_manage_event(request.user, event)
    if not allowed:
        return None, Response({'error': 'Only the organizer can manage guests.'}, status=status.HTTP_403_FORBIDDEN)
    return event, None


class GuestUpdateView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def patch(self, request, pk, ticket_id):
        event, err = _event_or_error(request, pk, staff_ok=True)
        if err:
            return err
        ticket = get_object_or_404(EventTicket, pk=ticket_id, event=event)
        fields = []
        if 'tags' in request.data:
            tags = request.data.get('tags')
            if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
                return Response({'error': 'tags must be a list of words.'}, status=status.HTTP_400_BAD_REQUEST)
            clean = []
            for t in tags:
                t = t.strip()[:30]
                if t and t.lower() not in [c.lower() for c in clean]:
                    clean.append(t)
            ticket.guest_tags = clean[:MAX_TAGS]
            fields.append('guest_tags')
        if 'note' in request.data:
            ticket.host_note = str(request.data.get('note') or '').strip()[:1000]
            fields.append('host_note')
        if fields:
            ticket.save(update_fields=[*fields, 'updated_at'])
        return Response({'id': str(ticket.id), 'guest_tags': ticket.guest_tags, 'host_note': ticket.host_note})


class ArrivalsView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk):
        event, err = _event_or_error(request, pk, staff_ok=True)
        if err:
            return err
        tickets = event.tickets.filter(first_check_in__isnull=False).order_by('-first_check_in')[:40]
        return Response([
            {'id': str(t.id), 'name': t.attendee_name, 'ticket_type': t.ticket_type_name, 'tags': t.guest_tags,
             'note': t.host_note, 'at': t.first_check_in, 'inside': t.status == EventTicket.Status.CHECKED_IN}
            for t in tickets
        ])


def notify_arrival(ticket, gate_name=''):
    """Push to the organizer and event staff when a guest is scanned in for the first time (event.arrival_alerts)."""
    from apps.accounts.modules import module_enabled
    event = ticket.event
    mode = event.arrival_alerts
    if mode == Event.ArrivalAlerts.OFF or not module_enabled('guest_management'):
        return 0
    if mode == Event.ArrivalAlerts.TAGGED and not ticket.guest_tags:
        return 0
    from apps.core.fcm import send_push_to_event_staff
    tags = f" ({', '.join(ticket.guest_tags)})" if ticket.guest_tags else ''
    when = timezone.localtime(ticket.first_check_in or timezone.now()).strftime('%I:%M %p').lstrip('0')
    body = ' · '.join(x for x in [gate_name, when] if x)
    try:
        return send_push_to_event_staff(event, f'{ticket.attendee_name}{tags} is IN', body,
                                        {'type': 'guest_arrival', 'event_id': str(event.id), 'ticket_id': str(ticket.id)})
    except Exception as e:  # an alert must never break the gate
        logger.warning('Arrival alert failed for %s: %s', ticket.id, e)
        return 0


def audience_tickets(event, audience):
    """Tickets the message goes to. audience: all | not_arrived | inside | tag:<tag> | type:<ticket type id>."""
    qs = event.tickets.select_related('user').exclude(status__in=[EventTicket.Status.CANCELLED, EventTicket.Status.RESERVED])
    if audience == 'not_arrived':
        return qs.filter(first_check_in__isnull=True)
    if audience == 'inside':
        return qs.filter(status=EventTicket.Status.CHECKED_IN)
    if audience.startswith('tag:'):
        tag = audience[4:].lower()
        return [t for t in qs if tag in [x.lower() for x in t.guest_tags]]
    if audience.startswith('type:'):
        return qs.filter(ticket_type_id=audience[5:] or None)
    return qs


def _recipients(tickets):
    """One per email address: {email: (name, user_id)}."""
    out = {}
    for t in tickets:
        email = (t.attendee_email or '').strip().lower()
        if email and email not in out:
            out[email] = (t.attendee_name, t.user_id)
    return out


BACKGROUND_OVER = 20


def send_to_guests(event, subject, body, recipients, background=False, people=None):
    """Email each recipient (one connection), plus app push to those with the app. Returns how many emails went out.

    background=True (from a request): bigger sends run in a thread, because emails are paced to the provider's
    per-second limit and hundreds of guests would take minutes. It then returns how many were queued."""
    if background and len(recipients) > BACKGROUND_OVER:
        import threading
        from django.db import connection as db_connection

        def run():
            try:
                _send_to_guests(event, subject, body, recipients, people)
            finally:
                db_connection.close()  # this thread's own DB connection
        threading.Thread(target=run, daemon=True, name=f'guest-mail-{event.id}').start()
        return len(recipients)
    return _send_to_guests(event, subject, body, recipients, people)


def _send_to_guests(event, subject, body, recipients, people=None):
    """people: {email: Person} to fill in {name}, {pass_link}… for each recipient (Announcements)."""
    from apps.core.email import event_url, from_email
    from apps.core.email_layout import brand_for, render
    brand = brand_for(event)
    sent = 0
    connection = get_connection(fail_silently=True)
    messages = []
    for email, (name, _) in recipients.items():
        person = (people or {}).get(email)
        subj, text_ = (fill(subject, person, event), fill(body, person, event)) if person else (subject, body)
        text, html = render(brand=brand, title=subj, preheader=text_[:120], name=name, paragraphs=[text_],
                            details=[('Event', event.title)], button=('Event page', event_url(event)))
        msg = EmailMultiAlternatives(subject=f'{subj} · {event.title}', body=text, from_email=from_email(event), to=[email],
                                     connection=connection, reply_to=[brand.reply_to] if brand.reply_to else None)
        msg.attach_alternative(html, 'text/html')
        messages.append(msg)
    try:
        sent = connection.send_messages(messages) or 0
    except Exception as e:
        logger.warning('Guest message emails failed for %s: %s', event.id, e)
    # App push to guests who use the app
    try:
        from apps.accounts.models import FCMToken
        from apps.core.fcm import send_push_notification
        user_ids = [u for (_, u) in recipients.values() if u]
        for token in FCMToken.objects.filter(user_id__in=user_ids).values_list('token', flat=True):
            send_push_notification(token, f'{event.title}: {subject}', body[:180], {'type': 'guest_message', 'event_id': str(event.id)})
    except Exception as e:
        logger.warning('Guest message push failed for %s: %s', event.id, e)
    return sent


class GuestMessagesView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk):
        event, err = _event_or_error(request, pk)
        if err:
            return err
        msgs = list(event.guest_messages.filter(kind=GuestMessage.Kind.GUESTS).select_related('sent_by')[:50])
        counts = sms_counts([m.id for m in msgs])
        return Response([
            {'id': str(m.id), 'subject': m.subject, 'body': m.body, 'audience': m.audience, 'recipients': m.recipients,
             'sms_recipients': m.sms_recipients, 'sms': counts.get(m.id, empty_counts()),
             'sent_by': m.sent_by.get_full_name() or m.sent_by.email if m.sent_by_id else '', 'created_at': m.created_at}
            for m in msgs
        ])

    def post(self, request, pk):
        event, err = _event_or_error(request, pk)
        if err:
            return err
        subject = (request.data.get('subject') or '').strip()[:150]
        body = (request.data.get('body') or '').strip()[:3000]
        audience = (request.data.get('audience') or 'all').strip()[:80]
        if not subject or not body:
            return Response({'error': 'Write a subject and a message.'}, status=status.HTTP_400_BAD_REQUEST)
        if event.guest_messages.filter(created_at__gte=timezone.now() - timedelta(hours=1), sent_by__isnull=False).count() >= MESSAGES_PER_HOUR:
            return Response({'error': f'You can send {MESSAGES_PER_HOUR} messages an hour. Try again a little later.'},
                            status=status.HTTP_429_TOO_MANY_REQUESTS)
        tickets = audience_tickets(event, audience)
        recipients = _recipients(tickets)
        if not recipients:
            return Response({'error': 'No guests match who you chose.'}, status=status.HTTP_400_BAD_REQUEST)
        # Also by SMS: the subject and message as one text, paid from the organizer's SMS credits
        sms, phones, need = bool(request.data.get('sms')), [], 0
        if sms and sms_link_error(f'{subject} {body}'):
            return Response({'error': sms_link_error(f'{subject} {body}')}, status=status.HTTP_400_BAD_REQUEST)
        if sms:
            from apps.accounts.modules import module_enabled
            from apps.core.sms import sms_enabled
            from apps.platform.sms_credits import balance
            if not module_enabled('sms', event.organizer):
                return Response({'error': 'SMS isn’t available on your account.'}, status=status.HTTP_403_FORBIDDEN)
            phones = guest_phones(tickets)
            need, have = sms_cost(event, phones, f'{subject}. {body}'), balance(event.organizer)
            if request.data.get('dry_run'):
                return Response({'recipients': len(recipients), 'sms_recipients': len(phones), 'sms_credits': need, 'sms_balance': have,
                                 'sms_ready': sms_enabled()})
            if not sms_enabled():
                return Response({'error': 'SMS sending isn’t connected yet. Send by email for now.'}, status=status.HTTP_400_BAD_REQUEST)
            if need > have:
                return Response({'error': f'This needs {need:,} SMS credits and you have {have:,}. Request more in Plan & billing, or send by email only.'},
                                status=status.HTTP_400_BAD_REQUEST)
        if request.data.get('dry_run'):
            return Response({'recipients': len(recipients)})
        send_to_guests(event, subject, body, recipients, background=True)
        msg = GuestMessage.objects.create(event=event, subject=subject, body=body, audience=audience,
                                          recipients=len(recipients), sms_recipients=len(phones), sent_by=request.user,
                                          sms_text=sms_text(event, f'{subject}. {body}') if sms else '')
        if sms:
            queue_sms(msg, tickets)
            start_delivery(msg)
        return Response({'id': str(msg.id), 'recipients': msg.recipients, 'sms_recipients': msg.sms_recipients}, status=status.HTTP_201_CREATED)


def guest_phones(tickets):
    """One per Nepali mobile number among the guests."""
    from apps.core.sms import normalize
    return sorted({p for p in (normalize(t.contact_phone) for t in tickets) if p})


def sms_text(event, text):
    """Guest SMS: the event name first, kept to 3 SMS at most."""
    return f'{event.title}: {text}'.replace('\n', ' ')[:450]


def sms_cost(event, phones, text):
    from apps.platform.sms_credits import segments
    return len(phones) * segments(sms_text(event, text))


DELIVERY_STATUSES = [c for c, _ in MessageDelivery.Status.choices]


def empty_counts():
    return {st: 0 for st in DELIVERY_STATUSES}


def sms_counts(message_ids):
    """{message id: {queued, sending, sent, failed, no_credits, no_number}} for the SMS part of each message."""
    from django.db.models import Count
    out = {}
    rows = (MessageDelivery.objects.filter(message_id__in=message_ids, channel='sms')
            .values('message_id', 'status').annotate(n=Count('id')))
    for r in rows:
        out.setdefault(r['message_id'], empty_counts())[r['status']] = r['n']
    return out


class Person:
    """Someone a message goes to: an attendee (ticket) or an applicant (form response)."""
    __slots__ = ('name', 'email', 'phone', 'user_id', 'ticket', 'response')

    def __init__(self, name, email, phone, user_id=None, ticket=None, response=None):
        self.name, self.email, self.phone = name or '', (email or '').strip().lower(), phone or ''
        self.user_id, self.ticket, self.response = user_id, ticket, response

    @classmethod
    def of_ticket(cls, t):
        return cls(t.attendee_name, t.attendee_email, t.contact_phone, t.user_id, ticket=t)

    @classmethod
    def of_response(cls, r):
        return cls(r.submitter_name, r.submitter_email, r.submitter_phone, response=r)


def _first(name):
    return (name or '').strip().split(' ')[0] if (name or '').strip() else 'there'


def _pass_link(p, e):
    from apps.core.email import pass_url
    return pass_url(p.ticket) if p.ticket else ''


# Fill-ins an organizer can put in an announcement; each person gets their own. Unknown {words} stay as typed.
PLACEHOLDERS = {
    '{name}': lambda p, e: _first(p.name),
    '{full_name}': lambda p, e: p.name or 'there',
    '{event}': lambda p, e: e.title,
    '{ticket_no}': lambda p, e: p.ticket.ticket_number if p.ticket else '',
    '{pass_link}': _pass_link,
    '{app_no}': lambda p, e: p.response.number if p.response else '',
}
GUEST_ONLY = ('{ticket_no}', '{pass_link}')
APPLICANT_ONLY = ('{app_no}',)


def fill(text, person, event):
    """The text with {name}, {pass_link}… filled in for one person."""
    if not text or '{' not in text or person is None:
        return text
    for key, value in PLACEHOLDERS.items():
        if key in text:
            text = text.replace(key, value(person, event) or '')
    return text


LINK = re.compile(r'(https?://|www\.|\b[\w-]+\.(com|np|org|net|info|io|app|me|co)\b|\{pass_link\})', re.I)


def sms_link_error(text):
    """Links in SMS must be verified with the SMS provider first (they get filtered otherwise), so SMS carry none.
    Returns the error to show, or ''."""
    if text and LINK.search(text):
        return ('This SMS has a link. Links in SMS must first be verified by our SMS provider, and that takes time, so '
                'SMS with links can’t be sent for now. Please take the link out, or send it by email instead.')
    return ''


def personal(text):
    return any(k in (text or '') for k in PLACEHOLDERS)


def queue_sms(message, people):
    """One queued row per phone number (texted once even when it is on several tickets), and a `no_number` row for
    each person (by email) with no usable Nepali mobile. `people`: Person objects or tickets. Returns phones queued."""
    from apps.core.sms import normalize
    rows, phones, covered, missing = [], set(), set(), {}

    per_person = personal(message.sms_text)

    def row(p, **extra):
        text = fill(message.sms_text, p, message.event)[:600] if per_person else ''
        return MessageDelivery(message=message, ticket=p.ticket, response=p.response, name=p.name[:200], email=p.email[:254],
                               text=text, **extra)

    for p in people:
        p = p if isinstance(p, Person) else Person.of_ticket(p)
        phone = normalize(p.phone)
        if phone:
            covered.add(p.email)
            if phone not in phones:
                phones.add(phone)
                rows.append(row(p, phone=phone))
        else:
            key = p.email or f'{id(p)}'
            missing.setdefault(key, p)
    for key, p in missing.items():
        if key not in covered:
            rows.append(row(p, phone=p.phone[:30], status=MessageDelivery.Status.NO_NUMBER, reason='No Nepali mobile number'))
    MessageDelivery.objects.bulk_create(rows)
    return len(phones)


def start_delivery(message):
    """Send the queued SMS after the request commits: in a thread (SMS_SYNC=True in tests: right away)."""
    import threading
    from django.conf import settings
    from django.db import transaction
    run = lambda: deliver_sms(message.pk)  # noqa: E731
    transaction.on_commit(run if getattr(settings, 'SMS_SYNC', False) else lambda: threading.Thread(target=run, daemon=True).start())


def deliver_sms(message_id):
    """Text every queued row of a message on the organizer's credits. Each row is claimed before it is sent, so two
    workers (the thread and the resume job) never text the same number twice. Returns how many were sent."""
    from django.db.models import F
    from apps.platform.sms_credits import paid_sms
    S = MessageDelivery.Status
    message = GuestMessage.objects.select_related('event__organizer').filter(pk=message_id).first()
    if not message or not message.sms_text:
        return 0
    org, note, sent = message.event.organizer, f'{message.event.title}: guest SMS'[:255], 0
    while True:
        row = message.deliveries.filter(status=S.QUEUED, channel='sms').order_by('created_at', 'id').first()
        if not row:
            return sent
        if not MessageDelivery.objects.filter(pk=row.pk, status=S.QUEUED).update(
                status=S.SENDING, attempts=F('attempts') + 1, updated_at=timezone.now()):
            continue  # another worker took it
        try:
            result, reason, used = paid_sms(org, row.phone, row.text or message.sms_text, note)
        except Exception as e:  # one bad row must not stop the rest
            logger.warning('Guest SMS %s failed: %s', row.pk, e)
            result, reason, used = 'failed', 'Something went wrong while sending', 0
        if result == 'no_credits':
            # Out of credits: this one and everything still waiting stop here (nothing is charged)
            MessageDelivery.objects.filter(pk=row.pk).update(status=S.NO_CREDITS, reason=reason, updated_at=timezone.now())
            message.deliveries.filter(status=S.QUEUED).update(status=S.NO_CREDITS, reason=reason, updated_at=timezone.now())
            return sent
        status_ = {'sent': S.SENT, 'no_number': S.NO_NUMBER}.get(result, S.FAILED)
        MessageDelivery.objects.filter(pk=row.pk).update(
            status=status_, reason=reason[:255], credits=used, updated_at=timezone.now(),
            sent_at=timezone.now() if status_ == S.SENT else None)
        sent += status_ == S.SENT


STUCK_AFTER = timedelta(minutes=15)
RESUME_AFTER = timedelta(minutes=5)


def resume_deliveries(now=None):
    """Finish guest SMS cut short by a server restart. Run with the reminders job every 10 minutes.
    A row left `sending` for 15 minutes may or may not have gone out: it is marked failed (not resent by itself)."""
    S = MessageDelivery.Status
    now = now or timezone.now()
    MessageDelivery.objects.filter(status=S.SENDING, updated_at__lt=now - STUCK_AFTER).update(
        status=S.FAILED, reason='Interrupted while sending; it may not have arrived', updated_at=now)
    ids = (MessageDelivery.objects.filter(status=S.QUEUED, channel='sms', message__created_at__lt=now - RESUME_AFTER)
           .values_list('message_id', flat=True).distinct())
    return sum(deliver_sms(i) for i in list(ids))


class MessageDeliveriesView(APIView):
    """Who a guest message was texted to, with the result for each person."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk, message_id):
        event, err = _event_or_error(request, pk)
        if err:
            return err
        message = get_object_or_404(GuestMessage, pk=message_id, event=event)
        qs = message.deliveries.all()
        st = request.query_params.get('status')
        if st in DELIVERY_STATUSES:
            qs = qs.filter(status=st)
        return Response({
            'counts': sms_counts([message.id]).get(message.id, empty_counts()),
            'results': [{'id': str(d.id), 'name': d.name, 'email': d.email, 'phone': d.phone, 'status': d.status,
                         'status_display': d.get_status_display(), 'reason': d.reason, 'credits': d.credits,
                         'sent_at': d.sent_at, 'ticket_id': str(d.ticket_id) if d.ticket_id else None} for d in qs[:2000]],
        })


def record_reminder(event, subject, body, recipients, tickets, sms=''):
    """An automatic reminder goes in the message history (sent_by empty), and its SMS (when turned on) are queued
    like an announcement, so the organizer sees who got them and can resend the failed ones."""
    from apps.accounts.modules import module_enabled
    from apps.core.sms import sms_enabled
    texting = bool(sms) and module_enabled('sms', event.organizer) and sms_enabled()
    msg = GuestMessage.objects.create(event=event, subject=subject[:150], body=body, audience='all', by_email=True,
                                      recipients=len(recipients), sms_text=sms_text(event, sms) if texting else '')
    if texting:
        msg.sms_recipients = queue_sms(msg, tickets)
        msg.save(update_fields=['sms_recipients'])
        start_delivery(msg)
    return msg


def send_due_reminders(now=None):
    """Reminder emails for events starting tomorrow (sent ~24 h before) and soon (~2 h before). Each goes out once.
    Run by `manage.py send_event_reminders` every 10 minutes."""
    from apps.accounts.modules import module_enabled
    if not module_enabled('guest_management'):
        return 0
    now = now or timezone.now()
    events = Event.objects.filter(
        reminders_enabled=True, status__in=[Event.Status.PUBLISHED, Event.Status.ONGOING], date_tba=False, tickets_enabled=True,
        start_date__gte=timezone.localdate(now), start_date__lte=timezone.localdate(now) + timedelta(days=2),
    )
    sent = 0
    for event in events:
        starts = event.starts_at
        if not starts:
            continue
        left = starts - now
        for field, window, label in (
            ('reminder_day_sent_at', (timedelta(hours=2, minutes=30), timedelta(hours=25)), 'Tomorrow'),
            ('reminder_soon_sent_at', (timedelta(0), timedelta(hours=2, minutes=30)), 'Starting soon'),
        ):
            # Without a start time there is no sensible "2 hours before"
            if getattr(event, field) or not (window[0] < left <= window[1]) or (field == 'reminder_soon_sent_at' and not event.start_time):
                continue
            when = timezone.localtime(starts).strftime('%A %d %B, %I:%M %p').replace(' 0', ' ')
            body = (f'{event.title} is on {when} at {event.location}.\n\n'
                    + ('Your registration is confirmed; no ticket is needed.' if event.registration_only
                       else 'Have your QR pass ready at the gate (it is in your email and on the Eventlaya app).'))
            tickets = list(audience_tickets(event, 'all'))
            recipients = _recipients(tickets)
            sent += send_to_guests(event, f'{label}: {event.title}', body, recipients)
            record_reminder(event, f'{label}: {event.title}', body, recipients, tickets,
                            f'{label.lower()} {when}, {event.location}.' if event.reminders_sms else '')
            setattr(event, field, now)
            event.save(update_fields=[field])
    return sent
