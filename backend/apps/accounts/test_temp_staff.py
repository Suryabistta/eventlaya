"""Staff invited by mobile number (SMS sign-in details, mobile-number sign-in) and temporary (event-only) staff."""
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from apps.accounts import modules
from apps.accounts.models import PlatformModule
from apps.accounts.team import ACCESS_GRACE, PHONE_ONLY_EMAIL_DOMAIN
from apps.events.models import Event, EventGate, StaffGateAssignment
from apps.voting import sms

User = get_user_model()
TEAM = '/api/auth/team/'
LOGIN = '/api/auth/login/'


@override_settings(SMS_PROVIDER='console')
class StaffInviteTests(APITestCase):
    def setUp(self):
        cache.clear()
        modules.clear_cache()
        self.addCleanup(modules.clear_cache)
        sms.console_outbox.clear()
        self.organizer = User.objects.create_user(
            username='org', email='org@example.com', password='password123', role=User.Role.ORGANIZER,
            organization_name='BP4 Entertainment',
        )
        today = date.today()
        self.event = Event.objects.create(
            organizer=self.organizer, title='Film Night', slug='film-night', location='Dharan',
            start_date=today, end_date=today + timedelta(days=1), status=Event.Status.PUBLISHED,
        )
        self.gate = EventGate.objects.create(event=self.event, name='Main gate', order=0)
        self.client.force_authenticate(user=self.organizer)

    def login(self, identifier, password):
        return APIClient().post(LOGIN, {'email': identifier, 'password': password}, format='json')

    # ---- mobile number invites ----

    def test_invite_by_mobile_texts_details_and_signs_in_with_the_number(self):
        res = self.client.post(TEAM, {'phone': '+977 984-1234567', 'first_name': 'Ram'}, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.data)
        member = User.objects.get(id=res.data['id'])
        self.assertEqual(member.phone, '9841234567')
        self.assertTrue(member.email.endswith('@' + PHONE_ONLY_EMAIL_DOMAIN))
        # The stand-in email is never shown
        self.assertEqual(res.data['email'], '')
        self.assertEqual(res.data['sign_in_id'], '9841234567')
        self.assertTrue(res.data['sms_sent'])
        to, text = sms.console_outbox[-1]
        self.assertEqual(to, '9841234567')
        self.assertIn(res.data['temporary_password'], text)
        self.assertIn('BP4 Entertainment', text)

        signed_in = self.login('9841234567', res.data['temporary_password'])
        self.assertEqual(signed_in.status_code, status.HTTP_200_OK, signed_in.data)
        self.assertEqual(signed_in.data['user']['email'], '')
        self.assertEqual(self.login('9841234567', 'wrong-password').status_code, status.HTTP_401_UNAUTHORIZED)

    def test_email_sign_in_still_works_and_email_invites_text_when_a_mobile_is_given(self):
        res = self.client.post(TEAM, {'email': 'crew@example.com', 'phone': '9801111111'}, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertTrue(res.data['sms_sent'])
        self.assertEqual(self.login('crew@example.com', res.data['temporary_password']).status_code, status.HTTP_200_OK)
        self.assertEqual(self.login('9801111111', res.data['temporary_password']).status_code, status.HTTP_200_OK)

    def test_invite_needs_a_valid_mobile_or_email(self):
        self.assertEqual(self.client.post(TEAM, {}, format='json').status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.client.post(TEAM, {'phone': '12345'}, format='json').status_code, status.HTTP_400_BAD_REQUEST)

    def test_same_mobile_twice_is_the_same_member(self):
        self.client.post(TEAM, {'phone': '9841234567'}, format='json')
        again = self.client.post(TEAM, {'phone': '984-123-4567'}, format='json')
        self.assertEqual(again.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('already on your team', again.data['error'])

    def test_two_accounts_with_one_number_need_the_matching_password(self):
        User.objects.create_user(username='att', email='att@example.com', password='attendee-pass', phone='9841234567',
                                 role=User.Role.ATTENDEE)
        res = self.client.post(TEAM, {'phone': '9841234567'}, format='json')
        staff_pw = res.data['temporary_password']
        self.assertEqual(self.login('9841234567', staff_pw).data['user']['role'], 'staff')
        self.assertEqual(self.login('9841234567', 'attendee-pass').data['user']['role'], 'attendee')

    def test_reset_password_texts_the_new_one(self):
        member_id = self.client.post(TEAM, {'phone': '9841234567'}, format='json').data['id']
        res = self.client.patch(f'{TEAM}{member_id}/', {'reset_password': True}, format='json')
        self.assertTrue(res.data['sms_sent'])
        self.assertIn(res.data['temporary_password'], sms.console_outbox[-1][1])

    def test_gate_staff_screen_accepts_a_mobile_number(self):
        res = self.client.post('/api/events/staff-assign/', {
            'event_id': str(self.event.id), 'gate_id': str(self.gate.id), 'staff_email': '9841234567', 'staff_name': 'Sita Rai',
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.data)
        self.assertTrue(res.data['staff_created'])
        self.assertTrue(res.data['sms_sent'])
        self.assertEqual(res.data['sign_in_id'], '9841234567')
        self.assertEqual(res.data['staff_email'], '')
        member = User.objects.get(id=res.data['staff_id'])
        self.assertEqual((member.first_name, member.last_name, member.team_owner), ('Sita', 'Rai', self.organizer))
        self.assertIsNone(member.staff_access_until)  # older clients don't send `access`: long-term, as before

    # ---- temporary (event-only) staff ----

    def test_event_only_member_gets_access_until_the_event_ends_plus_grace(self):
        res = self.client.post(TEAM, {
            'phone': '9841234567', 'access': 'temporary', 'event_id': str(self.event.id), 'gate_id': str(self.gate.id),
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.data)
        member = User.objects.get(id=res.data['id'])
        self.assertEqual(member.staff_access_until, self.event.ends_at + ACCESS_GRACE)
        self.assertEqual(res.data['access'], 'temporary')
        self.assertFalse(res.data['access_ended'])
        assignment = StaffGateAssignment.objects.get(staff=member, event=self.event)
        self.assertEqual(assignment.gate, self.gate)

    def test_organizer_picks_the_end_and_can_make_them_long_term(self):
        until = (timezone.localtime() + timedelta(days=3)).replace(microsecond=0)
        res = self.client.post(TEAM, {'phone': '9841234567', 'access': 'temporary', 'access_until': until.isoformat()},
                               format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.data)
        url = f"{TEAM}{res.data['id']}/"
        self.assertEqual(User.objects.get(id=res.data['id']).staff_access_until, until)
        # Past times are refused
        past = (timezone.now() - timedelta(hours=1)).isoformat()
        self.assertEqual(self.client.patch(url, {'access': 'temporary', 'access_until': past}, format='json').status_code,
                         status.HTTP_400_BAD_REQUEST)
        res = self.client.patch(url, {'access': 'team'}, format='json')
        self.assertEqual(res.data['access'], 'team')
        self.assertIsNone(res.data['access_until'])

    def test_temporary_without_event_or_end_is_refused(self):
        res = self.client.post(TEAM, {'phone': '9841234567', 'access': 'temporary'}, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_sign_in_and_sessions_stop_when_access_ends(self):
        res = self.client.post(TEAM, {'phone': '9841234567', 'access': 'temporary', 'event_id': str(self.event.id)},
                               format='json')
        password = res.data['temporary_password']
        signed_in = self.login('9841234567', password)
        self.assertEqual(signed_in.status_code, status.HTTP_200_OK)
        staff_client = APIClient()
        staff_client.credentials(HTTP_AUTHORIZATION=f"Bearer {signed_in.data['access']}")
        self.assertEqual(staff_client.get('/api/auth/me/').status_code, status.HTTP_200_OK)

        User.objects.filter(id=res.data['id']).update(staff_access_until=timezone.now() - timedelta(minutes=1))
        self.assertEqual(staff_client.get('/api/auth/me/').status_code, status.HTTP_401_UNAUTHORIZED)
        refused = self.login('9841234567', password)
        self.assertEqual(refused.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertIn('ended', str(refused.data['detail']))
        refresh = APIClient().post('/api/auth/refresh/', {'refresh': signed_in.data['refresh']}, format='json')
        self.assertEqual(refresh.status_code, status.HTTP_401_UNAUTHORIZED)
        # The organizer still sees them, marked as ended, and can extend
        listed = self.client.get(TEAM).data[0]
        self.assertTrue(listed['access_ended'])
        until = (timezone.now() + timedelta(days=1)).isoformat()
        self.client.patch(f"{TEAM}{res.data['id']}/", {'access': 'temporary', 'access_until': until}, format='json')
        self.assertEqual(self.login('9841234567', password).status_code, status.HTTP_200_OK)

    def test_assigning_temporary_staff_to_a_later_event_extends_access(self):
        res = self.client.post(TEAM, {'phone': '9841234567', 'access': 'temporary', 'event_id': str(self.event.id)},
                               format='json')
        later = Event.objects.create(
            organizer=self.organizer, title='Film Night 2', slug='film-night-2', location='Dharan',
            start_date=date.today() + timedelta(days=10), status=Event.Status.PUBLISHED,
        )
        gate = EventGate.objects.create(event=later, name='Main gate', order=0)
        assigned = self.client.post('/api/events/staff-assign/', {
            'event_id': str(later.id), 'gate_id': str(gate.id), 'staff_email': '9841234567',
        }, format='json')
        self.assertEqual(assigned.status_code, status.HTTP_201_CREATED, assigned.data)
        self.assertIn('access now lasts until', assigned.data['message'])
        self.assertEqual(User.objects.get(id=res.data['id']).staff_access_until, later.ends_at + ACCESS_GRACE)

    def test_temporary_staff_need_the_module(self):
        PlatformModule.objects.filter(slug='temp_staff').update(is_globally_enabled=False)
        modules.clear_cache()
        res = self.client.post(TEAM, {'phone': '9841234567', 'access': 'temporary', 'event_id': str(self.event.id)},
                               format='json')
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(res.json()['module'], 'temp_staff')
        # Long-term members still work
        self.assertEqual(self.client.post(TEAM, {'phone': '9841234567'}, format='json').status_code, status.HTTP_201_CREATED)


class ScanWithoutGatesTests(APITestCase):
    """Organizers can check people in before (or without) setting up any gates."""

    def test_organizer_scans_with_no_gates(self):
        from apps.events.models import EventTicket
        organizer = User.objects.create_user(username='o', email='o@example.com', password='x' * 10, role=User.Role.ORGANIZER)
        event = Event.objects.create(organizer=organizer, title='Meetup', slug='meetup', location='Itahari',
                                     start_date=date.today(), status=Event.Status.PUBLISHED)
        ticket = EventTicket.generate_ticket(event, 'Hari', 'hari@example.com')
        self.client.force_authenticate(user=organizer)
        res = self.client.post(f'/api/events/{event.id}/gate/scan/', {'qr_token': ticket.qr_token, 'scan_type': 'gate_in'},
                               format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.data)
        self.assertEqual(res.data['status'], 'gate_in')
        ticket.refresh_from_db()
        self.assertTrue(ticket.is_attended)


class GateActivityLogTests(APITestCase):
    """GET /api/events/<id>/gate/logs/: the Attendees page's gate activity, with filters and who scanned."""

    def test_logs_filters_and_scanner_name(self):
        from apps.events.models import EventTicket
        organizer = User.objects.create_user(username='o', email='o@example.com', password='x' * 10, role=User.Role.ORGANIZER,
                                             first_name='Asha', last_name='Gurung')
        event = Event.objects.create(organizer=organizer, title='Meetup', slug='meetup', location='Itahari',
                                     start_date=date.today(), status=Event.Status.PUBLISHED)
        gate = EventGate.objects.create(event=event, name='North', order=0)
        a = EventTicket.generate_ticket(event, 'Hari', 'hari@example.com')
        b = EventTicket.generate_ticket(event, 'Gita', 'gita@example.com')
        self.client.force_authenticate(user=organizer)
        scan = f'/api/events/{event.id}/gate/scan/'
        self.client.post(scan, {'qr_token': a.qr_token, 'scan_type': 'gate_in', 'gate_id': str(gate.id)}, format='json')
        self.client.post(scan, {'qr_token': a.qr_token, 'scan_type': 'gate_in', 'gate_id': str(gate.id)}, format='json')  # duplicate
        self.client.post(scan, {'qr_token': b.qr_token, 'scan_type': 'gate_in', 'gate_name': 'Main entrance'}, format='json')

        url = f'/api/events/{event.id}/gate/logs/'
        res = self.client.get(url)
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data['count'], 3)
        self.assertEqual(res.data['totals']['duplicate'], 1)
        self.assertEqual(res.data['results'][0]['scanned_by_name'], 'Asha Gurung')
        self.assertEqual(self.client.get(url, {'result': 'problem'}).data['count'], 1)
        self.assertEqual(self.client.get(url, {'gate': str(gate.id)}).data['count'], 2)
        self.assertEqual(self.client.get(url, {'gate': 'none'}).data['results'][0]['gate_name'], 'Main entrance')
        self.assertEqual(self.client.get(url, {'search': 'gita'}).data['count'], 1)

        stranger = User.objects.create_user(username='s', email='s@example.com', password='x' * 10, role=User.Role.STAFF)
        self.client.force_authenticate(user=stranger)
        self.assertEqual(self.client.get(url).status_code, status.HTTP_403_FORBIDDEN)
