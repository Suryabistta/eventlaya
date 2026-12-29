"""Superadmin → hide / show "Organised by" on any organizer's event page."""
from apps.accounts.test_whitelabel import TenantBase
from apps.platform.models import AdminAction


class HideOrganizerTests(TenantBase):
    def post(self, user, body):
        self.client.force_authenticate(user)
        r = self.client.post(f'/api/platform/events/{self.dff_event.id}/organizer/', body, format='json')
        self.client.force_authenticate(None)
        return r

    def public_value(self):
        return self.client.get('/api/events/public/dff-opening/', **self.on('eventlaya.com')).data['event']['hide_organizer']

    def test_superadmin_hides_and_shows_on_another_organizers_event(self):
        self.assertFalse(self.public_value())
        r = self.post(self.admin, {'hidden': True})
        self.assertEqual((r.status_code, r.data['hide_organizer']), (200, True))
        self.assertTrue(self.public_value())
        self.post(self.admin, {'hidden': True})  # no change: not logged twice
        self.assertEqual(AdminAction.objects.filter(kind=AdminAction.Kind.HID_ORGANIZER, target=self.dff).count(), 1)

        self.assertFalse(self.post(self.admin, {'hidden': False}).data['hide_organizer'])
        self.assertFalse(self.public_value())
        self.assertTrue(AdminAction.objects.filter(kind=AdminAction.Kind.SHOWED_ORGANIZER, target=self.dff).exists())

    def test_only_superadmin(self):
        self.assertEqual(self.post(self.dff, {'hidden': True}).status_code, 403)
        self.assertEqual(self.post(None, {'hidden': True}).status_code, 401)
        self.assertFalse(self.public_value())

    def test_needs_a_boolean(self):
        self.assertEqual(self.post(self.admin, {}).status_code, 400)
        self.assertEqual(self.post(self.admin, {'hidden': 'false'}).status_code, 400)
        self.assertFalse(self.public_value())
