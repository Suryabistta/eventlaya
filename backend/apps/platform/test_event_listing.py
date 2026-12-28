"""Superadmin → "Off Eventlaya": an event off Eventlaya's own lists stays on the organizer's white-label site and
opens by link everywhere."""
from apps.accounts.test_whitelabel import DFF_DOMAIN, TenantBase, make_event
from apps.events.models import Event
from apps.platform.models import AdminAction
from apps.seo.pages import _upcoming_events
from apps.seo.views import sitemap_events


class EventListingTests(TenantBase):
    def setUp(self):
        super().setUp()
        Event.objects.filter(pk=self.dff_event.pk).update(is_featured=True)

    def listing(self, event, listed, user=None):
        self.client.force_authenticate(user or self.admin)
        r = self.client.post(f'/api/platform/events/{event.id}/listing/', {'listed': listed}, format='json')
        self.client.force_authenticate(None)
        return r

    def slugs(self, host='eventlaya.com', **params):
        return sorted(e['slug'] for e in self.client.get('/api/events/public/', params, **self.on(host)).data)

    def test_off_eventlaya_but_on_own_site_and_by_link(self):
        self.assertEqual(self.slugs(), ['dff-opening', 'itahari-gig'])
        r = self.listing(self.dff_event, False)
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.data['listed_on_platform'], r.data['is_featured'], r.data['own_site']), (False, False, DFF_DOMAIN))
        self.assertTrue(AdminAction.objects.filter(kind=AdminAction.Kind.UNLISTED_EVENT, target=self.dff, note='Dff-Opening').exists())

        # Eventlaya (web, and api.eventlaya.com for the app): gone from the lists and from search
        self.assertEqual(self.slugs(), ['itahari-gig'])
        self.assertEqual(self.slugs('api.eventlaya.com'), ['itahari-gig'])
        self.assertEqual(self.slugs(search='Dff'), [])
        # The organizer's own site, custom domain and subdomain: still listed
        self.assertEqual(self.slugs(DFF_DOMAIN), ['dff-opening'])
        self.assertEqual(self.slugs('dff.eventlaya.com'), ['dff-opening'])
        # The event page opens by link on both
        self.assertEqual(self.client.get('/api/events/public/dff-opening/', **self.on('eventlaya.com')).status_code, 200)
        self.assertEqual(self.client.get('/api/events/public/dff-opening/', **self.on(DFF_DOMAIN)).status_code, 200)

        # Search engines / prerendered lists: off Eventlaya's, on the tenant's
        self.assertNotIn(self.dff_event, _upcoming_events())
        self.assertNotIn(self.dff_event, sitemap_events())

        # Back on
        self.assertTrue(self.listing(self.dff_event, True).data['listed_on_platform'])
        self.assertEqual(self.slugs(), ['dff-opening', 'itahari-gig'])
        self.assertTrue(AdminAction.objects.filter(kind=AdminAction.Kind.LISTED_EVENT).exists())

    def test_organizer_without_own_site_link_only(self):
        r = self.listing(self.other_event, False)
        self.assertEqual(r.data['own_site'], '')
        self.assertEqual(self.slugs(), ['dff-opening'])
        self.assertEqual(self.client.get('/api/events/public/itahari-gig/', **self.on('eventlaya.com')).status_code, 200)

    def test_cannot_feature_while_off_eventlaya(self):
        self.listing(self.other_event, False)
        self.client.force_authenticate(self.admin)
        r = self.client.post(f'/api/platform/events/{self.other_event.id}/feature/', {'is_featured': True}, format='json')
        self.assertEqual(r.status_code, 400)
        rows = {row['slug']: row for row in self.client.get('/api/platform/events/').data}
        self.assertFalse(rows['itahari-gig']['listed_on_platform'])
        self.assertTrue(rows['dff-opening']['listed_on_platform'])

    def test_only_superadmin(self):
        self.assertEqual(self.listing(self.dff_event, False, user=self.dff).status_code, 403)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.post(f'/api/platform/events/{self.dff_event.id}/listing/', {'listed': False}, format='json').status_code, 401)
        self.assertTrue(Event.objects.get(pk=self.dff_event.pk).listed_on_platform)

    def test_past_list_too(self):
        make_event(self.other, 'itahari-old', days=-20)
        self.listing(self.other_event, False)
        self.assertNotIn('itahari-gig', self.slugs(when='past'))
