"""Superadmin → the order of featured events, as visitors see it."""
from apps.accounts.test_whitelabel import TenantBase, make_event
from apps.events.models import Event


class FeaturedOrderTests(TenantBase):
    def setUp(self):
        super().setUp()
        self.a, self.b, self.c = (make_event(self.other, s, days=d) for s, d in (('a', 10), ('b', 20), ('c', 30)))

    def call(self, url, body, user=None):
        self.client.force_authenticate(user or self.admin)
        r = self.client.post(f'/api/platform/events/{url}', body, format='json')
        self.client.force_authenticate(None)
        return r

    def feature(self, *events, on=True):
        for e in events:
            self.assertEqual(self.call(f'{e.pk}/feature/', {'is_featured': on}).status_code, 200)

    def order(self, *events, **kw):
        return self.call('featured-order/', {'ids': [str(e.pk) for e in events]}, **kw)

    def slugs(self, n):
        return [e['slug'] for e in self.client.get('/api/events/public/', **self.on('eventlaya.com')).data][:n]

    def test_new_ones_go_last_and_the_superadmin_reorders(self):
        self.feature(self.c, self.a, self.b)
        self.assertEqual(self.slugs(3), ['c', 'a', 'b'])
        self.assertEqual(self.order(self.b, self.c, self.a).status_code, 200)
        self.assertEqual(self.slugs(3), ['b', 'c', 'a'])
        self.client.force_authenticate(self.admin)
        rows = self.client.get('/api/platform/events/').data
        self.assertEqual([r['slug'] for r in rows][:3], ['b', 'c', 'a'])

    def test_featured_before_ranks_existed_go_by_date(self):
        Event.objects.filter(pk__in=[self.a.pk, self.b.pk]).update(is_featured=True)
        self.assertEqual(self.slugs(2), ['a', 'b'])

    def test_old_rank_does_not_sort_unfeatured_events(self):
        self.feature(self.c, self.a, self.b)
        self.feature(self.c, self.a, self.b, on=False)
        self.assertEqual([s for s in self.slugs(9) if s in 'abc'], ['a', 'b', 'c'])
        self.feature(self.b, self.c)
        self.assertEqual(self.slugs(2), ['b', 'c'])

    def test_left_out_ones_follow(self):
        self.feature(self.a, self.b, self.c)
        self.order(self.c)
        self.assertEqual(self.slugs(3), ['c', 'a', 'b'])

    def test_refused(self):
        self.feature(self.a)
        self.assertEqual(self.order(self.a, self.b).status_code, 400)  # b isn't featured
        self.assertEqual(self.order(self.a, self.a).status_code, 400)
        self.assertEqual(self.order().status_code, 400)
        self.assertEqual(self.order(self.a, user=self.other).status_code, 403)
