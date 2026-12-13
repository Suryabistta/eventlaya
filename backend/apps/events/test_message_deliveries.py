"""SMS delivery records for guest messages: who was texted, who failed and why, and sends cut short by a restart."""
from datetime import time, timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.accounts.modules import clear_cache
from apps.core.sms import SmsResult, provider_reply
from .guests import deliver_sms, queue_sms, resume_deliveries
from .models import Event, EventTicket, GuestMessage, MessageDelivery

User = get_user_model()
S = MessageDelivery.Status


class ProviderReplyTests(SimpleTestCase):
    """Aakash can answer HTTP 200 and still refuse in the body: that is not "sent"."""

    def test_replies(self):
        self.assertTrue(provider_reply(200, {'error': False, 'data': {'valid': [{'mobile': '9812345678'}], 'invalid': []}}))
        no_balance = provider_reply(200, {'error': True, 'message': 'Not enough balance.'})
        self.assertFalse(no_balance)
        self.assertIn('not your credits', no_balance.reason)  # Eventlaya's provider account, not the organizer's
        self.assertFalse(provider_reply(200, {'error': False, 'data': {'valid': [], 'invalid': ['981']}}))
        self.assertFalse(provider_reply(200, None))  # not JSON
        self.assertEqual(provider_reply(401, {'message': 'Invalid token'}).reason, 'Invalid token')
        self.assertFalse(provider_reply(500, None))

    def test_send_sms_reads_the_body(self):
        from apps.core import sms
        reply = mock.Mock(status_code=200, json=lambda: {'error': True, 'message': 'Not enough balance.'})
        with override_settings(AAKASH_SMS_TOKEN='t'), mock.patch.object(sms.requests, 'post', return_value=reply):
            result = sms.send_sms('9812345678', 'Hi')
        self.assertFalse(result)
        self.assertIn('not your credits', result.reason)
        self.assertEqual(sms.send_sms('12345', 'Hi').reason, 'Not a Nepali mobile number')


@override_settings(SMS_SYNC=True)
class MessageDeliveryTests(APITestCase):
    def setUp(self):
        clear_cache()
        self.addCleanup(clear_cache)
        self.org = User.objects.create_user(username='org', email='org@x.com', password='x', role=User.Role.ORGANIZER)
        self.event = Event.objects.create(organizer=self.org, title='Gala', slug='gala', location='Dharan',
                                          start_date=timezone.localdate(), start_time=time(23, 59), status='published')
        for n, e, p in [('Hari', 'hari@x.com', '9812345678'), ('Sita', 'sita@x.com', '+977 981-2345679'), ('Ram', 'ram@x.com', ''),
                        ('Sita 2', 'sita2@x.com', '9812345679'),  # same phone as Sita: texted once
                        ('Hari again', 'hari@x.com', '')]:  # Hari has a number on another ticket: not "no number"
            EventTicket.generate_ticket(event=self.event, name=n, email=e, phone=p, price=0)
        self.client.force_authenticate(self.org)
        self.url = f'/api/events/{self.event.id}/guest-messages/'

    def credit(self, n):
        from apps.platform.models import SmsCreditEntry
        SmsCreditEntry.objects.create(organization=self.org, kind='top_up', credits=n)

    def send(self, results):
        """Post an SMS message with send_sms answering `results` in turn."""
        with mock.patch('apps.core.sms.sms_enabled', return_value=True), \
                mock.patch('apps.core.sms.send_sms', side_effect=results) as send, self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(self.url, {'subject': 'Gates open', 'body': 'Come early', 'sms': True}, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        return r.data['id'], send

    def test_records_sent_failed_and_no_number(self):
        from apps.platform.sms_credits import balance
        self.credit(5)
        msg_id, send = self.send([SmsResult(True), SmsResult(False, 'The SMS provider rejected the number')])
        self.assertEqual(send.call_count, 2)
        self.assertEqual(balance(self.org), 4)  # the failed one is refunded
        rows = {d.phone or d.name: d for d in MessageDelivery.objects.filter(message_id=msg_id)}
        self.assertEqual(sorted(d.status for d in rows.values()), ['failed', 'no_number', 'sent'])
        failed = next(d for d in rows.values() if d.status == S.FAILED)
        self.assertEqual(failed.reason, 'The SMS provider rejected the number')
        self.assertEqual(rows['Ram'].status, S.NO_NUMBER)
        sent = next(d for d in rows.values() if d.status == S.SENT)
        self.assertEqual((sent.credits, sent.attempts), (1, 1))
        self.assertIsNotNone(sent.sent_at)
        # The history and the per-person list
        counts = self.client.get(self.url).data[0]['sms']
        self.assertEqual((counts['sent'], counts['failed'], counts['no_number'], counts['queued']), (1, 1, 1, 0))
        d = self.client.get(f'{self.url}{msg_id}/deliveries/?status=failed').data
        self.assertEqual(len(d['results']), 1)
        self.assertEqual(d['results'][0]['reason'], 'The SMS provider rejected the number')
        self.assertEqual(d['counts']['sent'], 1)

    def test_email_only_message_has_no_rows(self):
        r = self.client.post(self.url, {'subject': 's', 'body': 'b'}, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertFalse(MessageDelivery.objects.exists())
        self.assertEqual(self.client.get(self.url).data[0]['sms']['sent'], 0)

    def test_running_out_of_credits_stops_the_rest(self):
        msg = GuestMessage.objects.create(event=self.event, subject='s', body='b', sms_text='Gala: hi')
        queue_sms(msg, self.event.tickets.all())
        self.credit(1)
        with mock.patch('apps.core.sms.sms_enabled', return_value=True), \
                mock.patch('apps.core.sms.send_sms', return_value=SmsResult(True)) as send:
            self.assertEqual(deliver_sms(msg.pk), 1)
        self.assertEqual(send.call_count, 1)
        statuses = sorted(msg.deliveries.values_list('status', flat=True))
        self.assertEqual(statuses, ['no_credits', 'no_number', 'sent'])

    def test_resume_finishes_a_send_cut_short(self):
        self.credit(10)
        msg = GuestMessage.objects.create(event=self.event, subject='s', body='b', sms_text='Gala: hi')
        queue_sms(msg, self.event.tickets.all())
        old = timezone.now() - timedelta(minutes=30)
        GuestMessage.objects.filter(pk=msg.pk).update(created_at=old)
        # One number was mid-send when the server restarted: it may have gone out, so it is not sent again
        stuck = msg.deliveries.filter(status=S.QUEUED).first()
        MessageDelivery.objects.filter(pk=stuck.pk).update(status=S.SENDING)
        MessageDelivery.objects.filter(pk=stuck.pk).update(updated_at=old)
        with mock.patch('apps.core.sms.sms_enabled', return_value=True), \
                mock.patch('apps.core.sms.send_sms', return_value=SmsResult(True)) as send:
            self.assertEqual(resume_deliveries(), 1)
            self.assertEqual(resume_deliveries(), 0)  # nothing left: no double sends
        self.assertEqual(send.call_count, 1)
        stuck.refresh_from_db()
        self.assertEqual(stuck.status, S.FAILED)
        self.assertIn('Interrupted', stuck.reason)

    def test_resume_leaves_fresh_messages_to_their_own_thread(self):
        msg = GuestMessage.objects.create(event=self.event, subject='s', body='b', sms_text='Gala: hi')
        queue_sms(msg, self.event.tickets.all())
        with mock.patch('apps.core.sms.send_sms') as send:
            self.assertEqual(resume_deliveries(), 0)
        send.assert_not_called()

    def test_a_claimed_row_is_not_sent_twice(self):
        self.credit(10)
        msg = GuestMessage.objects.create(event=self.event, subject='s', body='b', sms_text='Gala: hi')
        queue_sms(msg, self.event.tickets.all())
        first = msg.deliveries.filter(status=S.QUEUED).order_by('created_at', 'id').first()
        MessageDelivery.objects.filter(pk=first.pk).update(status=S.SENDING)  # another worker has it
        with mock.patch('apps.core.sms.sms_enabled', return_value=True), \
                mock.patch('apps.core.sms.send_sms', return_value=SmsResult(True)) as send:
            deliver_sms(msg.pk)
        self.assertEqual(send.call_count, 1)
        self.assertNotIn(first.phone, [c.args[0] for c in send.call_args_list])

    def test_only_the_organizer_sees_deliveries(self):
        msg = GuestMessage.objects.create(event=self.event, subject='s', body='b', sms_text='x')
        other = User.objects.create_user(username='o2', email='o2@x.com', password='x', role=User.Role.ORGANIZER)
        self.client.force_authenticate(other)
        self.assertEqual(self.client.get(f'{self.url}{msg.id}/deliveries/').status_code, 403)
