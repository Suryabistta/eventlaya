"""Announcements P2: fill-ins ({name}, {pass_link}…), saved templates, reminders in the history, superadmin SMS report."""
from datetime import datetime, time, timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.accounts.modules import clear_cache
from apps.core.sms import SmsResult
from apps.dynamic_forms.models import Form, FormResponse
from .guests import send_due_reminders
from .models import Event, EventTicket, GuestMessage, MessageDelivery

User = get_user_model()
SMS_ON = 'apps.core.sms.sms_enabled'
SEND = 'apps.core.sms.send_sms'


@override_settings(SMS_SYNC=True)
class AnnouncementP2Tests(APITestCase):
    def setUp(self):
        clear_cache()
        self.addCleanup(clear_cache)
        self.org = User.objects.create_user(username='org', email='org@x.com', password='x', role=User.Role.ORGANIZER)
        self.event = Event.objects.create(organizer=self.org, title='Fest', slug='fest', location='Dharan',
                                          start_date=timezone.localdate(), start_time=time(23, 59), status='published')
        self.hari = EventTicket.generate_ticket(event=self.event, name='Hari Bahadur Rai', email='hari@x.com', phone='9812345678', price=0)
        self.sita = EventTicket.generate_ticket(event=self.event, name='Sita', email='sita@x.com', phone='9812345670', price=0)
        form = Form.objects.create(organizer=self.org, event=self.event, title='Apply', slug='apply', status='published')
        self.app = FormResponse.objects.create(form=form, event=self.event, submitter_name='Asha Gurung', submitter_email='asha@a.com',
                                               submitter_phone='9801111111', review_status='accepted', number='APP-7')
        self.client.force_authenticate(self.org)
        self.url = f'/api/events/{self.event.id}/announcements/'

    def credit(self, n):
        from apps.platform.models import SmsCreditEntry
        SmsCreditEntry.objects.create(organization=self.org, kind='top_up', credits=n)

    def post(self, data):
        with mock.patch(SMS_ON, return_value=True), mock.patch(SEND, return_value=SmsResult(True)) as send, \
                self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(self.url, data, format='json')
        return r, send

    # Fill-ins
    def test_each_person_gets_their_own_sms_and_email(self):
        self.credit(20)
        msg = {'subject': 'Hi {name}', 'body': 'Your ticket is {ticket_no}', 'sms': True}
        quote, _ = self.post({**msg, 'dry_run': True})
        self.assertRegex(quote.data['sms_sample'], r'^Fest: Hi (Hari|Sita)\. Your ticket is TKT-')  # one person's, as an example
        self.assertEqual(quote.data['sms_credits'], 2)  # one SMS each, as filled in
        r, send = self.post(msg)
        self.assertEqual(r.status_code, 201, r.data)
        texts = {c.args[0]: c.args[1] for c in send.call_args_list}
        self.assertEqual(texts['9812345678'], f'Fest: Hi Hari. Your ticket is {self.hari.ticket_number}')
        self.assertIn('Hi Sita.', texts['9812345670'])
        emails = {m.to[0]: m for m in mail.outbox}
        self.assertTrue(emails['hari@x.com'].subject.startswith('Hi Hari ·'))
        self.assertIn(self.hari.ticket_number, emails['hari@x.com'].body)
        self.assertEqual(MessageDelivery.objects.exclude(text='').count(), 2)

    def test_pass_link_by_email(self):
        r, _ = self.post({'subject': 'Your pass', 'body': 'Open it: {pass_link}'})
        self.assertEqual(r.status_code, 201, r.data)
        emails = {m.to[0]: m for m in mail.outbox}
        self.assertIn(f'/ticket/{self.hari.qr_token}', emails['hari@x.com'].body)

    def test_no_links_in_sms(self):
        """Links in SMS must be verified with the provider first, so an SMS never carries one."""
        self.credit(20)
        for body in ['Pass: {pass_link}', 'See https://eventlaya.com/e/fest', 'Visit www.fest.np', 'Go to eventlaya.com']:
            r, send = self.post({'subject': 's', 'body': body, 'sms': True})
            self.assertEqual(r.status_code, 400, body)
            self.assertIn('must first be verified by our SMS provider', r.data['error'])
            send.assert_not_called()
        self.assertEqual(self.post({'subject': 's', 'body': 'Doors open at 5. See you!', 'sms': True})[0].status_code, 201)
        # The Attendees "Message guests" form too
        old = self.client.post(f'/api/events/{self.event.id}/guest-messages/', {'subject': 's', 'body': 'https://x.com', 'sms': True}, format='json')
        self.assertEqual(old.status_code, 400)

    def test_applicant_number_fill_in(self):
        self.credit(5)
        r, send = self.post({'to': 'applicants', 'body': 'Namaste {name}, {app_no} is shortlisted', 'email': False, 'sms': True})
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(send.call_args[0][1], 'Fest: Namaste Asha, APP-7 is shortlisted')

    def test_fill_in_for_the_wrong_people_is_refused(self):
        r, _ = self.post({'subject': 's', 'body': 'Your {app_no}'})
        self.assertEqual(r.status_code, 400)
        self.assertIn('{app_no}', r.data['error'])
        r, _ = self.post({'to': 'applicants', 'subject': 's', 'body': '{ticket_no}'})
        self.assertEqual(r.status_code, 400)

    def test_resend_costs_each_persons_own_text(self):
        self.credit(20)
        long_name = 'x' * 170
        EventTicket.objects.filter(pk=self.hari.pk).update(attendee_name=long_name)
        r, _ = self.post({'body': 'Hi {full_name}', 'email': False, 'sms': True})
        MessageDelivery.objects.update(status=MessageDelivery.Status.FAILED)
        q = self.client.post(f'{self.url}{r.data["id"]}/resend/', {'dry_run': True}, format='json').data
        self.assertEqual(q['count'], 2)
        self.assertEqual(q['sms_credits'], 3)  # the long name needs 2 SMS, Sita's 1

    # Templates
    def test_templates_crud_and_privacy(self):
        t = '/api/events/announcement-templates/'
        r = self.client.post(t, {'name': 'Pass reminder', 'kind': 'guests', 'subject': 'Your pass', 'body': 'Here: {pass_link}'}, format='json')
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(self.client.post(t, {'name': '', 'body': 'x'}, format='json').status_code, 400)
        self.assertEqual(self.client.post(t, {'name': 'n', 'body': 'x', 'kind': 'nobody'}, format='json').status_code, 400)
        self.assertEqual([x['name'] for x in self.client.get(t).data], ['Pass reminder'])
        one = f'{t}{r.data["id"]}/'
        self.assertEqual(self.client.patch(one, {'name': 'Pass link'}, format='json').data['name'], 'Pass link')
        other = User.objects.create_user(username='o2', email='o2@x.com', password='x', role=User.Role.ORGANIZER)
        self.client.force_authenticate(other)
        self.assertEqual(self.client.get(t).data, [])
        self.assertEqual(self.client.delete(one).status_code, 404)
        attendee = User.objects.create_user(username='a', email='a@x.com', password='x', role=User.Role.ATTENDEE)
        self.client.force_authenticate(attendee)
        self.assertEqual(self.client.get(t).status_code, 403)
        self.client.force_authenticate(self.org)
        self.assertEqual(self.client.delete(one).status_code, 204)

    # Reminders in the history
    def test_reminder_is_recorded_with_its_sms_and_doesnt_use_the_hourly_limit(self):
        self.credit(10)
        start = timezone.make_aware(datetime.combine(timezone.localdate() + timedelta(days=1), time(18, 0)))
        Event.objects.filter(pk=self.event.pk).update(start_date=start.date(), start_time=time(18, 0), reminders_sms=True)
        with mock.patch(SMS_ON, return_value=True), mock.patch(SEND, return_value=SmsResult(True)) as send, \
                self.captureOnCommitCallbacks(execute=True):
            send_due_reminders(now=start - timedelta(hours=20))
        self.assertEqual(send.call_count, 2)
        m = GuestMessage.objects.get()
        self.assertIsNone(m.sent_by_id)
        listed = self.client.get(self.url).data[0]
        self.assertTrue(listed['automatic'])
        self.assertEqual((listed['sms']['sent'], listed['recipients']), (2, 2))
        GuestMessage.objects.bulk_create([GuestMessage(event=self.event, subject='auto', body='b') for _ in range(6)])
        self.assertEqual(self.post({'subject': 's', 'body': 'b'})[0].status_code, 201)  # automatic ones don't count

    def test_email_only_reminder_is_recorded_without_sms_rows(self):
        start = timezone.make_aware(datetime.combine(timezone.localdate() + timedelta(days=1), time(18, 0)))
        Event.objects.filter(pk=self.event.pk).update(start_date=start.date(), start_time=time(18, 0))
        send_due_reminders(now=start - timedelta(hours=20))
        m = GuestMessage.objects.get()
        self.assertEqual((m.sms_text, m.deliveries.count(), m.recipients), ('', 0, 2))

    # Superadmin report
    def test_superadmin_report(self):
        self.credit(10)
        with mock.patch(SMS_ON, return_value=True), \
                mock.patch(SEND, side_effect=[SmsResult(True), SmsResult(False, 'Provider down')]), self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.url, {'subject': 's', 'body': 'b', 'sms': True}, format='json')
        self.assertEqual(self.client.get('/api/platform/sms/report/').status_code, 403)
        admin = User.objects.create_user(username='ad', email='ad@x.com', password='x', role='superadmin')
        self.client.force_authenticate(admin)
        r = self.client.get('/api/platform/sms/report/?days=7').data
        self.assertEqual((r['totals']['sent'], r['totals']['failed'], r['totals']['credits_used']), (1, 1, 1))
        org = r['organizations'][0]
        self.assertEqual((org['organization_email'], org['sent'], org['failed'], org['credits_used'], org['balance']), ('org@x.com', 1, 1, 1, 9))
        self.assertEqual(r['reasons'], [{'reason': 'Provider down', 'count': 1}])
