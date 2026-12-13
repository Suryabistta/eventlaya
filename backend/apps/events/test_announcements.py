"""Announcements: attendees or applicants, by email and/or SMS, picked by hand or by group, and resend the failed."""
from datetime import time
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.accounts.modules import clear_cache
from apps.core.sms import SmsResult
from apps.dynamic_forms.models import Form, FormResponse
from .models import Event, EventTicket, MessageDelivery

User = get_user_model()
S = MessageDelivery.Status
SMS_ON = 'apps.core.sms.sms_enabled'
SEND = 'apps.core.sms.send_sms'


@override_settings(SMS_SYNC=True)
class AnnouncementTests(APITestCase):
    def setUp(self):
        clear_cache()
        self.addCleanup(clear_cache)
        self.org = User.objects.create_user(username='org', email='org@x.com', password='x', role=User.Role.ORGANIZER)
        self.event = Event.objects.create(organizer=self.org, title='Fest', slug='fest', location='Dharan',
                                          start_date=timezone.localdate(), start_time=time(23, 59), status='published')
        mk = lambda n, e, p: EventTicket.generate_ticket(event=self.event, name=n, email=e, phone=p, price=0)  # noqa: E731
        self.hari, self.sita, self.ram = mk('Hari', 'hari@x.com', '9812345678'), mk('Sita', 'sita@x.com', '9812345679'), mk('Ram', 'ram@x.com', '')
        form = Form.objects.create(organizer=self.org, event=self.event, title='Apply', slug='apply', status='published')
        app = lambda n, p, st: FormResponse.objects.create(form=form, event=self.event, submitter_name=n,  # noqa: E731
                                                           submitter_email=f'{n.lower()}@a.com', submitter_phone=p, review_status=st)
        self.a1, self.a2, self.a3 = app('Asha', '9801111111', 'accepted'), app('Bina', '9802222222', 'rejected'), app('Chet', '', 'accepted')
        self.client.force_authenticate(self.org)
        self.url = f'/api/events/{self.event.id}/announcements/'

    def credit(self, n):
        from apps.platform.models import SmsCreditEntry
        SmsCreditEntry.objects.create(organization=self.org, kind='top_up', credits=n)

    def post(self, data, results=None):
        with mock.patch(SMS_ON, return_value=True), mock.patch(SEND, side_effect=results or (lambda *a: SmsResult(True))) as send, \
                self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(self.url, data, format='json')
        return r, send

    def test_accepted_applicants_by_sms_only(self):
        self.credit(10)
        quote, _ = self.post({'to': 'applicants', 'audience': 'accepted', 'body': 'Shortlist out', 'email': False, 'sms': True, 'dry_run': True})
        self.assertEqual((quote.data['people'], quote.data['sms_recipients'], quote.data['sms_no_number'], quote.data['sms_credits']), (2, 1, 1, 1))
        r, send = self.post({'to': 'applicants', 'audience': 'accepted', 'body': 'Shortlist out', 'email': False, 'sms': True})
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(send.call_count, 1)
        self.assertEqual(send.call_args[0][0], '9801111111')
        self.assertEqual(send.call_args[0][1], 'Fest: Shortlist out')
        self.assertEqual(len(mail.outbox), 0)  # SMS only
        self.assertEqual((r.data['kind'], r.data['sms']['queued'], r.data['sms']['no_number']), ('applicants', 1, 1))  # sent after the reply
        self.assertEqual(self.client.get(self.url).data[0]['sms']['sent'], 1)
        row = MessageDelivery.objects.get(status=S.SENT)
        self.assertEqual(row.response_id, self.a1.id)

    def test_picked_attendees_get_email_and_sms(self):
        self.credit(10)
        r, send = self.post({'to': 'guests', 'ids': [str(self.hari.id), str(self.ram.id)], 'subject': 'Gate 2', 'body': 'Use gate 2', 'sms': True})
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data['audience'], 'selected')
        self.assertEqual(r.data['recipients'], 2)
        self.assertEqual(send.call_count, 1)  # Ram has no number
        self.assertEqual(sorted(m.to[0] for m in mail.outbox), ['hari@x.com', 'ram@x.com'])

    def test_ids_from_another_event_are_ignored(self):
        other = Event.objects.create(organizer=self.org, title='Other', slug='other', location='X', start_date=timezone.localdate(), status='published')
        stranger = EventTicket.generate_ticket(event=other, name='Z', email='z@x.com', phone='9811111111', price=0)
        r, _ = self.post({'ids': [str(stranger.id)], 'subject': 's', 'body': 'b'})
        self.assertEqual(r.status_code, 400)

    def test_resend_failed_only(self):
        self.credit(10)
        r, _ = self.post({'subject': 'Hi', 'body': 'All', 'sms': True}, results=[SmsResult(True), SmsResult(False, 'Provider down')])
        msg_id = r.data['id']
        sms = self.client.get(self.url).data[0]['sms']
        self.assertEqual((sms['sent'], sms['failed']), (1, 1))
        resend = f'{self.url}{msg_id}/resend/'
        self.assertEqual(self.client.post(resend, {'dry_run': True}, format='json').data['count'], 1)
        with mock.patch(SMS_ON, return_value=True), mock.patch(SEND, return_value=SmsResult(True)) as send, \
                self.captureOnCommitCallbacks(execute=True):
            ok = self.client.post(resend, {}, format='json')
        self.assertEqual(ok.status_code, 202, ok.data)
        self.assertEqual(send.call_count, 1)  # only the failed one
        detail = self.client.get(f'{self.url}{msg_id}/deliveries/').data
        self.assertEqual((detail['message']['id'], detail['message']['subject']), (msg_id, 'Hi'))  # the page opens from a link
        counts = detail['counts']
        self.assertEqual((counts['sent'], counts['failed'], counts['no_number']), (2, 0, 1))
        self.assertEqual(MessageDelivery.objects.filter(attempts=2).count(), 1)
        with mock.patch(SMS_ON, return_value=True):
            self.assertEqual(self.client.post(resend, {}, format='json').status_code, 400)  # nothing left

    def test_resend_needs_credits(self):
        self.credit(2)
        r, _ = self.post({'subject': 'Hi', 'body': 'All', 'sms': True}, results=[SmsResult(True), SmsResult(True)])
        MessageDelivery.objects.filter(status=S.SENT).update(status=S.FAILED)
        with mock.patch(SMS_ON, return_value=True):
            bad = self.client.post(f'{self.url}{r.data["id"]}/resend/', {}, format='json')
        self.assertEqual(bad.status_code, 400)
        self.assertIn('credits', bad.data['error'])

    def test_not_enough_credits_sends_nothing(self):
        self.credit(1)
        r, send = self.post({'subject': 'Hi', 'body': 'All', 'sms': True})
        self.assertEqual(r.status_code, 400)
        send.assert_not_called()
        self.assertEqual(len(mail.outbox), 0)

    def test_needs_a_channel_and_text(self):
        self.assertEqual(self.post({'body': 'x', 'email': False, 'sms': False})[0].status_code, 400)
        self.assertEqual(self.post({'subject': '', 'body': 'x'})[0].status_code, 400)  # email needs a subject

    def test_sms_module_off_blocks_announcements(self):
        from apps.accounts.models import PlatformModule
        PlatformModule.objects.filter(slug='sms').update(is_globally_enabled=False)
        clear_cache()
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_works_without_guest_management(self):
        from apps.accounts.models import PlatformModule
        PlatformModule.objects.filter(slug='guest_management').update(is_globally_enabled=False)
        clear_cache()
        self.credit(5)
        r, send = self.post({'ids': [str(self.sita.id)], 'body': 'Hello', 'email': False, 'sms': True})
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(send.call_count, 1)

    def test_applicants_need_the_applications_module(self):
        from apps.accounts.models import PlatformModule
        PlatformModule.objects.filter(slug='applications').update(is_globally_enabled=False)
        clear_cache()
        self.assertEqual(self.post({'to': 'applicants', 'subject': 's', 'body': 'b'})[0].status_code, 403)

    def test_list_has_both_kinds_and_only_the_organizer_sees_it(self):
        self.post({'subject': 'One', 'body': 'b'})
        self.post({'to': 'applicants', 'subject': 'Two', 'body': 'b'})
        self.assertEqual([m['kind'] for m in self.client.get(self.url).data], ['applicants', 'guests'])
        self.assertEqual(len(self.client.get(f'/api/events/{self.event.id}/guest-messages/').data), 1)  # Attendees card: guests only
        other = User.objects.create_user(username='o2', email='o2@x.com', password='x', role=User.Role.ORGANIZER)
        self.client.force_authenticate(other)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_account_phone_is_used_when_the_ticket_has_none(self):
        buyer = User.objects.create_user(username='b', email='b@x.com', password='x', role=User.Role.ATTENDEE, phone='9845678901')
        t = EventTicket.generate_ticket(event=self.event, name='Buyer', email='b@x.com', phone='', price=0, user=buyer)
        self.credit(5)
        r, send = self.post({'ids': [str(t.id)], 'body': 'Hi', 'email': False, 'sms': True})
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(send.call_args[0][0], '9845678901')
