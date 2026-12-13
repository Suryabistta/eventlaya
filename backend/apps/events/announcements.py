"""Announcements (module `sms`; applicants also need `applications`): message attendees or applicants by email
(plus app push) and/or SMS on the organizer's credits, see who each SMS reached, and resend the ones that failed.

GET  /api/events/<id>/announcements/                          messages sent (attendees and applicants), with SMS counts
POST /api/events/<id>/announcements/                          {to, audience, ids?, subject, body, email, sms, dry_run?}
        to: guests | applicants. audience: guests all | not_arrived | inside | tag:<t> | type:<id>; applicants all |
        pending | accepted | rejected. ids: tickets / applications picked by hand (then audience is "selected").
        dry_run: who it would reach and what the SMS costs, nothing sent.
GET  /api/events/<id>/announcements/<msg>/deliveries/?status=  each person's SMS result
POST /api/events/<id>/announcements/<msg>/resend/              {ids?, dry_run?} text the failed ones again (failed and
        not-enough-credits rows; `ids` to pick some). People without a number can't be resent.
"""
from datetime import timedelta

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .guests import (DELIVERY_STATUSES, Person, _event_or_error, audience_tickets, empty_counts, queue_sms, send_to_guests,
                     sms_counts, sms_text, start_delivery)
from .models import GuestMessage, MessageDelivery

BULK_PER_HOUR = 5        # announcements to a whole group, per event
PICKED_PER_HOUR = 30     # to people picked by hand (one person's SMS, a few selected rows)
MAX_PICKED = 1000
APPLICANT_AUDIENCES = ('all', 'pending', 'accepted', 'rejected')
RESENDABLE = (MessageDelivery.Status.FAILED, MessageDelivery.Status.NO_CREDITS)


def _err(msg, code=status.HTTP_400_BAD_REQUEST):
    return Response({'error': msg}, status=code)


def _ids(value):
    import uuid
    out = []
    for v in value if isinstance(value, list) else []:
        try:
            out.append(uuid.UUID(str(v)))
        except ValueError:
            continue
    return out[:MAX_PICKED]


def people_for(event, to, audience, ids):
    """[Person] the announcement goes to."""
    if to == GuestMessage.Kind.APPLICANTS:
        from apps.dynamic_forms.models import FormResponse
        qs = FormResponse.objects.filter(event=event, ticket__isnull=True)
        if ids:
            qs = qs.filter(pk__in=ids)
        elif audience != 'all':
            qs = qs.filter(review_status=audience)
        return [Person.of_response(r) for r in qs]
    if ids:
        tickets = audience_tickets(event, 'all').filter(pk__in=ids)
    else:
        tickets = audience_tickets(event, audience)
    return [Person.of_ticket(t) for t in tickets]


def email_recipients(people):
    """One per email address: {email: (name, user_id)}."""
    out = {}
    for p in people:
        if p.email and p.email not in out:
            out[p.email] = (p.name, p.user_id)
    return out


def sms_ready_for(event):
    """(ok, error response) for texting on this organizer's credits."""
    from apps.accounts.modules import module_enabled
    from apps.core.sms import sms_enabled
    if not module_enabled('sms', event.organizer):
        return False, _err('SMS isn’t available on your account.', status.HTTP_403_FORBIDDEN)
    if not sms_enabled():
        return False, _err('SMS sending isn’t connected yet. Send by email for now.')
    return True, None


def message_dict(m, counts):
    return {
        'id': str(m.id), 'kind': m.kind, 'audience': m.audience, 'subject': m.subject, 'body': m.body,
        'by_email': m.by_email, 'recipients': m.recipients, 'sms_recipients': m.sms_recipients, 'sms_text': m.sms_text,
        'sms': counts.get(m.id, empty_counts()),
        'sent_by': (m.sent_by.get_full_name() or m.sent_by.email) if m.sent_by_id else '', 'created_at': m.created_at,
    }


class AnnouncementsView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk):
        event, err = _event_or_error(request, pk)
        if err:
            return err
        msgs = list(event.guest_messages.select_related('sent_by')[:100])
        counts = sms_counts([m.id for m in msgs])
        return Response([message_dict(m, counts) for m in msgs])

    def post(self, request, pk):
        from apps.accounts.modules import module_enabled
        from apps.platform.sms_credits import balance, segments
        event, err = _event_or_error(request, pk)
        if err:
            return err
        d = request.data
        to = d.get('to') or GuestMessage.Kind.GUESTS
        if to not in GuestMessage.Kind.values:
            return _err('Choose attendees or applicants.')
        if to == GuestMessage.Kind.APPLICANTS and not module_enabled('applications', event.organizer):
            return _err('Applications aren’t available on your account.', status.HTTP_403_FORBIDDEN)
        ids = _ids(d.get('ids'))
        audience = 'selected' if ids else (d.get('audience') or 'all').strip()[:80]
        if to == GuestMessage.Kind.APPLICANTS and not ids and audience not in APPLICANT_AUDIENCES:
            return _err('Choose which applicants.')
        by_email, by_sms = bool(d.get('email', True)), bool(d.get('sms'))
        if not by_email and not by_sms:
            return _err('Choose email, SMS or both.')
        subject = (d.get('subject') or '').strip()[:150]
        body = (d.get('body') or '').strip()[:3000]
        dry = bool(d.get('dry_run'))
        if not dry and (not body or (by_email and not subject)):
            return _err('Write a subject and a message.' if by_email else 'Write the message.')

        people = people_for(event, to, audience, ids)
        emails = email_recipients(people) if by_email else {}
        from apps.core.sms import normalize
        phones = {normalize(p.phone) for p in people} - {None} if by_sms else set()
        text = sms_text(event, f'{subject}. {body}' if subject else body) if by_sms else ''
        quote = {'people': len(people), 'recipients': len(emails), 'sms_recipients': len(phones)}
        if by_sms:
            from apps.core.sms import sms_enabled
            if not module_enabled('sms', event.organizer):
                return _err('SMS isn’t available on your account.', status.HTTP_403_FORBIDDEN)
            per = segments(text) if text else 1
            quote.update(sms_segments=per, sms_credits=len(phones) * per, sms_balance=balance(event.organizer),
                         sms_ready=sms_enabled(), sms_no_number=len(people) - len([p for p in people if normalize(p.phone)]))
        if dry:
            return Response(quote)
        if not people or (not emails and not phones):
            return _err('No one to send to: nobody matches, or they have no email or mobile number.')
        if by_sms:
            ok, err = sms_ready_for(event)
            if not ok:
                return err
            if quote['sms_credits'] > quote['sms_balance']:
                return _err(f'This needs {quote["sms_credits"]:,} SMS credits and you have {quote["sms_balance"]:,}. '
                            'Request more in Plan & billing.')
        since = timezone.now() - timedelta(hours=1)
        recent = event.guest_messages.filter(created_at__gte=since)
        if ids and recent.filter(audience='selected').count() >= PICKED_PER_HOUR:
            return _err(f'You can send {PICKED_PER_HOUR} messages to picked people an hour. Try again a little later.',
                        status.HTTP_429_TOO_MANY_REQUESTS)
        if not ids and recent.exclude(audience='selected').count() >= BULK_PER_HOUR:
            return _err(f'You can send {BULK_PER_HOUR} announcements an hour. Try again a little later.',
                        status.HTTP_429_TOO_MANY_REQUESTS)

        with transaction.atomic():
            msg = GuestMessage.objects.create(
                event=event, kind=to, audience=audience, subject=subject or body[:150], body=body, by_email=by_email,
                recipients=len(emails), sms_recipients=len(phones), sms_text=text, sent_by=request.user)
            if by_sms:
                queue_sms(msg, people)
                start_delivery(msg)
        if emails:
            send_to_guests(event, msg.subject, body, emails, background=True)
        return Response(message_dict(msg, sms_counts([msg.id])), status=status.HTTP_201_CREATED)


def _message(request, pk, message_id):
    event, err = _event_or_error(request, pk)
    if err:
        return None, err
    return get_object_or_404(GuestMessage.objects.select_related('event__organizer'), pk=message_id, event=event), None


class AnnouncementDeliveriesView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk, message_id):
        msg, err = _message(request, pk, message_id)
        if err:
            return err
        qs = msg.deliveries.all()
        st = request.query_params.get('status')
        if st in DELIVERY_STATUSES:
            qs = qs.filter(status=st)
        return Response({
            'counts': sms_counts([msg.id]).get(msg.id, empty_counts()),
            'results': [{'id': str(x.id), 'name': x.name, 'email': x.email, 'phone': x.phone, 'status': x.status,
                         'status_display': x.get_status_display(), 'reason': x.reason, 'credits': x.credits,
                         'attempts': x.attempts, 'sent_at': x.sent_at,
                         'ticket_id': str(x.ticket_id) if x.ticket_id else None,
                         'response_id': str(x.response_id) if x.response_id else None} for x in qs[:3000]],
        })


class AnnouncementResendView(APIView):
    """Text the failed ones again, on credits (only the ones that go through are charged)."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk, message_id):
        from apps.platform.sms_credits import balance, segments
        msg, err = _message(request, pk, message_id)
        if err:
            return err
        if not msg.sms_text:
            return _err('This message wasn’t sent by SMS.')
        rows = msg.deliveries.filter(status__in=RESENDABLE, channel='sms')
        ids = _ids(request.data.get('ids'))
        if ids:
            rows = rows.filter(pk__in=ids)
        count = rows.count()
        need, have = count * segments(msg.sms_text), balance(msg.event.organizer)
        if request.data.get('dry_run'):
            return Response({'count': count, 'sms_credits': need, 'sms_balance': have})
        if not count:
            return _err('Nothing to resend: no failed SMS left.')
        ok, err = sms_ready_for(msg.event)
        if not ok:
            return err
        if need > have:
            return _err(f'This needs {need:,} SMS credits and you have {have:,}. Request more in Plan & billing.')
        queued = rows.update(status=MessageDelivery.Status.QUEUED, reason='', updated_at=timezone.now())
        start_delivery(msg)
        return Response({'queued': queued, 'sms_credits': need}, status=status.HTTP_202_ACCEPTED)
