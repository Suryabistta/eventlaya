"""Credits on passes (module pass_credits): Organised by / Managed by at the bottom of every pass."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.accounts.models import PlatformModule
from apps.accounts.modules import clear_cache
from apps.events.models import Event, EventTicket

User = get_user_model()


class PassEventCase(APITestCase):
    """An organizer with a published event (with a partner credit) and one ticket."""

    def setUp(self):
        clear_cache()
        self.org = User.objects.create_user(username='org@x.com', email='org@x.com', password='pw-12345678', role='organizer',
                                            organization_name='BP4 Entertainment')
        self.event = Event.objects.create(
            organizer=self.org, title='Screening', slug='screening', location='Friends Cinema, Dharan',
            start_date=timezone.localdate() + timedelta(days=5), status=Event.Status.PUBLISHED,
            managed_by='eventlaya', managed_by_logo='/media/uploads/logo/x.png', managed_by_label='Event managed by',
        )
        self.ticket = EventTicket.generate_ticket(self.event, 'Asha', 'asha@x.com')

    def login(self, user):
        self.client.force_authenticate(user)

    def credits(self):
        return self.client.get(f'/api/events/passes/{self.ticket.qr_token}/').data['event']['pass_credits']

    def turn_on(self, **fields):
        self.login(self.org)
        res = self.client.patch(f'/api/events/{self.event.id}/', fields, format='json')
        self.assertEqual(res.status_code, 200, res.content)
        self.client.force_authenticate(None)
        return res


class PassCreditsTests(PassEventCase):
    def test_off_by_default(self):
        self.assertEqual(self.credits(), [])

    def test_organizer_switches_both_on(self):
        res = self.turn_on(pass_show_organizer=True, pass_show_managed_by=True)
        self.assertEqual([c['kind'] for c in res.data['pass_credits']], ['organizer', 'managed_by'])
        credits = self.credits()
        self.assertEqual([(c['label'], c['name']) for c in credits],
                         [('Organised by', 'BP4 Entertainment'), ('Event managed by', 'eventlaya')])
        self.assertEqual(credits[1]['logo'], '/media/uploads/logo/x.png')
        # Same list on the public event page and in My tickets
        self.assertEqual(self.client.get('/api/events/public/screening/').data['event']['pass_credits'], credits)

    def test_each_switch_is_separate(self):
        self.turn_on(pass_show_managed_by=True)
        self.assertEqual([c['kind'] for c in self.credits()], ['managed_by'])

    def test_managed_by_needs_a_name_or_a_logo(self):
        Event.objects.filter(pk=self.event.pk).update(managed_by='  ')
        self.turn_on(pass_show_managed_by=True)
        self.assertEqual([(c['name'], c['logo']) for c in self.credits()], [('', '/media/uploads/logo/x.png')])
        self.turn_on(pass_managed_by_style='text')  # text needs a name: nothing to show
        self.assertEqual(self.credits(), [])

    def test_text_style_shows_the_name_only(self):
        self.turn_on(pass_show_managed_by=True, pass_managed_by_style='text')
        self.assertEqual([(c['name'], c['logo']) for c in self.credits()], [('eventlaya', None)])

    def test_custom_wording_name_and_logo_for_the_pass(self):
        res = self.turn_on(pass_show_organizer=True, pass_organizer_label='Organized by', pass_organizer_name='  BP4 Entertainments  ',
                           pass_organizer_logo='/media/uploads/logo/bp4.png', pass_show_managed_by=True, pass_managed_by_logo='/media/uploads/logo/small.png')
        self.assertEqual(res.data['pass_organizer_name'], 'BP4 Entertainments')
        self.assertEqual([(c['label'], c['name'], c['logo']) for c in self.credits()], [
            ('Organized by', 'BP4 Entertainments', '/media/uploads/logo/bp4.png'),
            ('Event managed by', 'eventlaya', '/media/uploads/logo/small.png'),  # blank fields fall back to the partner credit
        ])
        # The organizer's settings show what blank fields fall back to; nobody else gets them
        self.assertEqual(res.data['pass_credit_defaults']['organizer']['name'], 'BP4 Entertainment')
        self.assertIsNone(self.client.get('/api/events/public/screening/').data['event']['pass_credit_defaults'])

    def test_logo_must_be_a_link(self):
        self.login(self.org)
        res = self.client.patch(f'/api/events/{self.event.id}/', {'pass_organizer_logo': 'javascript:alert(1)'}, format='json')
        self.assertEqual(res.status_code, 400)

    def test_hidden_organizer_stays_hidden_on_the_pass(self):
        Event.objects.filter(pk=self.event.pk).update(hide_organizer=True)
        self.turn_on(pass_show_organizer=True, pass_show_managed_by=True)
        self.assertEqual([c['kind'] for c in self.credits()], ['managed_by'])

    def test_my_tickets_carry_the_credits(self):
        self.turn_on(pass_show_organizer=True)
        attendee = User.objects.create_user(username='asha@x.com', email='asha@x.com', password='pw-12345678', role='attendee')
        EventTicket.objects.filter(pk=self.ticket.pk).update(user=attendee)
        self.login(attendee)
        event = self.client.get('/api/me/tickets/').data['results'][0]['event']
        self.assertEqual([c['name'] for c in event['pass_credits']], ['BP4 Entertainment'])

    def test_module_off_hides_credits_and_keeps_switches(self):
        self.turn_on(pass_show_organizer=True)
        PlatformModule.objects.filter(slug='pass_credits').update(is_globally_enabled=False)
        clear_cache()
        self.assertEqual(self.credits(), [])
        # The switch can't be changed while the module is off
        self.login(self.org)
        self.client.patch(f'/api/events/{self.event.id}/', {'pass_show_organizer': False, 'pass_show_managed_by': True, 'pass_organizer_name': 'X'}, format='json')
        self.event.refresh_from_db()
        self.assertEqual((self.event.pass_show_organizer, self.event.pass_show_managed_by, self.event.pass_organizer_name), (True, False, ''))


class PassGatesOpenAndEmailTests(PassEventCase):
    """Gates open on passes (Event.show_gates_open) and the pass email's Gates open row and credits."""

    def gates(self, hour=10):
        from datetime import datetime, time
        start = self.event.start_date
        return timezone.make_aware(datetime.combine(start, time(hour, 0)))

    def pass_event(self):
        return self.client.get(f'/api/events/passes/{self.ticket.qr_token}/').data['event']

    def test_gates_open_is_private_until_switched_on(self):
        Event.objects.filter(pk=self.event.pk).update(gates_open_at=self.gates())
        self.assertIsNone(self.pass_event()['pass_gates_open'])
        self.turn_on(show_gates_open=True)
        self.assertIsNotNone(self.pass_event()['pass_gates_open'])
        # The raw scanning setting stays off the public event payload
        self.assertNotIn('gates_open_at', self.client.get('/api/events/public/screening/').data['event'])

    def test_pass_email_shows_gates_open_and_credits(self):
        from django.core import mail
        from django.test import override_settings
        from apps.core.email import send_ticket_email
        Event.objects.filter(pk=self.event.pk).update(gates_open_at=self.gates(), show_gates_open=True,
                                                     pass_show_organizer=True, pass_show_managed_by=True)
        self.event.refresh_from_db()
        with override_settings(FRONTEND_URL='https://eventlaya.com', EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend'):
            self.assertTrue(send_ticket_email(self.ticket, self.event))
        msg = mail.outbox[-1]
        html = msg.alternatives[0][0]
        self.assertIn('Gates open', msg.body)
        self.assertIn('10:00 AM', msg.body)
        self.assertIn('Organised by BP4 Entertainment', msg.body)
        self.assertIn('Event managed by', html)
        self.assertIn('https://eventlaya.com/media/uploads/logo/x.png', html)  # site path made absolute for mail clients

    def test_email_without_gates_open_has_no_row(self):
        from django.core import mail
        from django.test import override_settings
        from apps.core.email import send_ticket_email
        Event.objects.filter(pk=self.event.pk).update(gates_open_at=self.gates(), show_gates_open=False)
        self.event.refresh_from_db()
        with override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend'):
            send_ticket_email(self.ticket, self.event)
        self.assertNotIn('Gates open', mail.outbox[-1].body)
