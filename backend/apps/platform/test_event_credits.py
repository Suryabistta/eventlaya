"""Superadmin → Credits: the organizer line and partner credit on any organizer's event page."""
from apps.accounts.test_whitelabel import TenantBase
from apps.events.models import Event
from apps.platform.models import AdminAction


class EventCreditsTests(TenantBase):
    def save(self, body, user=None):
        self.client.force_authenticate(user or self.admin)
        r = self.client.post(f'/api/platform/events/{self.dff_event.id}/credits/', body, format='json')
        self.client.force_authenticate(None)
        return r

    def page(self):
        return self.client.get('/api/events/public/dff-opening/', **self.on('eventlaya.com')).data['event']

    def test_label(self):
        self.assertEqual(self.page()['organizer_label'], 'Organised by')
        self.assertEqual(self.save({'organizer_label': 'Presented by'}).data['organizer_label'], 'Presented by')
        self.assertEqual(self.page()['organizer_label'], 'Presented by')
        self.save({'organizer_label': 'Presented by'})  # no change: not logged again
        self.assertEqual(AdminAction.objects.filter(kind=AdminAction.Kind.CHANGED_CREDITS, target=self.dff).count(), 1)
        self.save({'organizer_label': ''})
        self.assertEqual(self.page()['organizer_label'], 'Organised by')

    def test_hide_and_partner(self):
        r = self.save({'hide_organizer': True, 'show_managed_by': True, 'managed_by': 'eventlaya', 'managed_by_label': 'Event System By:'})
        self.assertEqual(r.status_code, 200)
        page = self.page()
        self.assertTrue(page['hide_organizer'])
        self.assertEqual(page['managed_by_info'], {'name': 'eventlaya', 'logo': None, 'label': 'Event System By:'})

    def test_bad_values(self):
        self.assertEqual(self.save({'show_managed_by': True, 'managed_by': ' '}).status_code, 400)
        self.assertEqual(self.save({'managed_by_logo': 'javascript:alert(1)'}).status_code, 400)
        self.assertEqual(self.save({'organizer_label': 'x' * 41}).status_code, 400)

    def test_only_superadmin(self):
        self.assertEqual(self.save({'organizer_label': 'X'}, user=self.dff).status_code, 403)
        # Nor through the organizer's own event editor
        self.client.force_authenticate(self.dff)
        r = self.client.patch(f'/api/events/{self.dff_event.id}/', {'organizer_label': 'X', 'hide_organizer': True}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertNotIn('organizer_label', r.data)
        event = Event.objects.get(pk=self.dff_event.pk)
        self.assertEqual((event.organizer_label, event.hide_organizer), ('', False))
