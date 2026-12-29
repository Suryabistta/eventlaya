"""Superadmin → Featured events: pick events to list first on the events page (with a "Featured" badge).

GET  /api/platform/events/?search=&featured=1   published events, featured first (newest dates first otherwise)
POST /api/platform/events/<id>/feature/         {is_featured: bool}
POST /api/platform/events/featured-order/       {ids: [...]}  the featured events in the order visitors see them
POST /api/platform/events/<id>/listing/         {listed: bool}  on / off Eventlaya's own lists (white-label site keeps it)
POST /api/platform/events/<id>/organizer/       {hidden: bool}  hide / show "Organised by" on the event page
POST /api/platform/events/<id>/credits/         the whole credits line: organizer (show, wording) and partner credit
"""
from django.db import transaction
from django.db.models import Max, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.events.models import Event, featured_first
from apps.events.pass_credits import organizer_credit
from .models import AdminAction
from .org_admin import log
from .views import IsSuperadmin

LISTED = [Event.Status.PUBLISHED, Event.Status.ONGOING, Event.Status.COMPLETED]


def event_row(e):
    today = timezone.localdate()
    over = (e.end_date or e.start_date) < today if e.start_date else False
    return {
        'id': str(e.id), 'title': e.title, 'slug': e.slug, 'status': e.status, 'is_featured': e.is_featured,
        'hidden_by_admin': e.hidden_by_admin, 'hidden_reason': e.hidden_reason, 'listed_on_platform': e.listed_on_platform,
        'hide_organizer': e.hide_organizer, 'organizer_label': e.organizer_label, 'organizer_credit': organizer_credit(e.organizer)['name'],
        'show_managed_by': e.show_managed_by, 'managed_by_label': e.managed_by_label, 'managed_by': e.managed_by,
        'managed_by_logo': e.managed_by_logo,
        'start_date': e.start_date, 'location': e.location, 'over': over,
        'organizer': e.organizer.organization_name or e.organizer.get_full_name() or e.organizer.username,
        'own_site': _own_site(e.organizer),
    }


def _own_site(organizer):
    """Host of the organizer's live white-label site ('' if none): where an event off Eventlaya's lists still shows."""
    from apps.accounts.tenancy import live_branding_for_organizer, public_host
    branding = live_branding_for_organizer(organizer)
    return (public_host(branding) or '') if branding is not None else ''


class FeaturedEventListView(APIView):
    permission_classes = [IsSuperadmin]

    def get(self, request):
        qs = Event.objects.filter(status__in=LISTED).select_related('organizer', 'organizer__tenant_branding')
        search = request.query_params.get('search', '').strip()
        if search:
            qs = qs.filter(Q(title__icontains=search) | Q(organizer__organization_name__icontains=search) | Q(location__icontains=search))
        if request.query_params.get('featured') == '1':
            qs = qs.filter(is_featured=True)
        return Response([event_row(e) for e in qs.order_by(*featured_first(), '-start_date')[:100]])


class FeatureEventView(APIView):
    permission_classes = [IsSuperadmin]

    def post(self, request, pk):
        event = get_object_or_404(Event.objects.select_related('organizer'), pk=pk)
        featured = bool(request.data.get('is_featured'))
        if featured and not event.listed_on_platform:
            return Response({'error': 'This event is off Eventlaya’s lists. Show it on Eventlaya first, then feature it.'}, status=400)
        if event.is_featured != featured:
            event.is_featured = featured
            if featured:  # last in line: it doesn't push out the ones already placed
                event.featured_rank = (Event.objects.filter(is_featured=True).aggregate(m=Max('featured_rank'))['m'] or 0) + 1
            event.save(update_fields=['is_featured', 'featured_rank', 'updated_at'])
            log(request, event.organizer, AdminAction.Kind.FEATURED_EVENT if featured else AdminAction.Kind.UNFEATURED_EVENT, event.title)
        return Response(event_row(event))


class FeaturedOrderView(APIView):
    """POST /api/platform/events/featured-order/ {ids}: puts the featured events in this order everywhere on Eventlaya
    (home page, events page, the app). Featured events left out (ended ones, say) keep their order after these."""
    permission_classes = [IsSuperadmin]

    def post(self, request):
        ids = request.data.get('ids')
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids) or len(set(ids)) != len(ids):
            return Response({'error': 'Send the featured events’ ids in order.'}, status=400)
        with transaction.atomic():
            featured = {str(e.pk): e for e in Event.objects.select_for_update().filter(is_featured=True)
                        .order_by('featured_rank', 'start_date', 'start_time')}
            if any(i not in featured for i in ids):
                return Response({'error': 'The featured events changed meanwhile. Reload the page and try again.'}, status=400)
            ordered = [featured[i] for i in ids] + [e for i, e in featured.items() if i not in ids]
            for rank, e in enumerate(ordered, 1):
                e.featured_rank = rank
            Event.objects.bulk_update(ordered, ['featured_rank'])
        return Response({'ids': [str(e.pk) for e in ordered]})


class HideEventView(APIView):
    """POST /api/platform/events/<id>/hide/ {hidden: bool, reason}: moderation. A hidden event disappears from every
    public page and list and takes no sign-ups; its organizer sees the reason on their dashboard."""
    permission_classes = [IsSuperadmin]

    def post(self, request, pk):
        event = get_object_or_404(Event.objects.select_related('organizer'), pk=pk)
        hidden = bool(request.data.get('hidden'))
        reason = (request.data.get('reason') or '').strip()[:300]
        if hidden and not reason:
            return Response({'error': 'Say why it’s hidden; the organizer sees this.', 'reason': ['Required.']}, status=400)
        if event.hidden_by_admin != hidden or (hidden and reason != event.hidden_reason):
            event.hidden_by_admin, event.hidden_reason = hidden, reason if hidden else ''
            if hidden:
                event.is_featured = False  # a hidden event can't stay featured
            event.save(update_fields=['hidden_by_admin', 'hidden_reason', 'is_featured', 'updated_at'])
            log(request, event.organizer, AdminAction.Kind.HID_EVENT if hidden else AdminAction.Kind.UNHID_EVENT,
                f'{event.title}{": " + reason if hidden else ""}')
        return Response(event_row(event))


class EventListingView(APIView):
    """POST /api/platform/events/<id>/listing/ {listed: bool}: off = gone from Eventlaya's own lists (Explore, home
    page, search, city pages, sitemap, the app's list, voting list) but still listed on the organizer's white-label
    site, and the event page and registration still work by link. Featuring only orders Eventlaya's lists, so an
    unlisted event stops being featured."""
    permission_classes = [IsSuperadmin]

    def post(self, request, pk):
        event = get_object_or_404(Event.objects.select_related('organizer'), pk=pk)
        listed = bool(request.data.get('listed'))
        if event.listed_on_platform != listed:
            event.listed_on_platform = listed
            if not listed:
                event.is_featured = False
            event.save(update_fields=['listed_on_platform', 'is_featured', 'updated_at'])
            log(request, event.organizer, AdminAction.Kind.LISTED_EVENT if listed else AdminAction.Kind.UNLISTED_EVENT, event.title)
        return Response(event_row(event))


class HideOrganizerView(APIView):
    """POST /api/platform/events/<id>/organizer/ {hidden: bool}: hide or show the "Organised by" line and the
    organizer's name in the Organizer box on the event page. The partner credit and contact details stay."""
    permission_classes = [IsSuperadmin]

    def post(self, request, pk):
        event = get_object_or_404(Event.objects.select_related('organizer'), pk=pk)
        hidden = request.data.get('hidden')
        if not isinstance(hidden, bool):
            return Response({'error': 'Send hidden as true or false.'}, status=400)
        if event.hide_organizer != hidden:
            event.hide_organizer = hidden
            event.save(update_fields=['hide_organizer', 'updated_at'])
            log(request, event.organizer, AdminAction.Kind.HID_ORGANIZER if hidden else AdminAction.Kind.SHOWED_ORGANIZER, event.title)
        return Response(event_row(event))


class EventCreditsSerializer(serializers.ModelSerializer):
    class Meta:
        model = Event
        fields = ['hide_organizer', 'organizer_label', 'show_managed_by', 'managed_by_label', 'managed_by', 'managed_by_logo']

    def validate_managed_by_logo(self, value):
        from .catalog import safe_url
        return safe_url(value, 'Logo')

    def validate(self, data):
        show = data.get('show_managed_by', self.instance.show_managed_by)
        if show and not data.get('managed_by', self.instance.managed_by).strip():
            raise serializers.ValidationError({'managed_by': 'Enter the partner’s name, or turn this off.'})
        return data


class EventCreditsView(APIView):
    """POST /api/platform/events/<id>/credits/: the line under the event title on any organizer's event page. The
    organizer part (show, wording) is the superadmin's alone; the partner credit is also in the organizer's own editor."""
    permission_classes = [IsSuperadmin]

    def post(self, request, pk):
        event = get_object_or_404(Event.objects.select_related('organizer'), pk=pk)
        s = EventCreditsSerializer(event, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        changed = [k for k, v in s.validated_data.items() if getattr(event, k) != v]
        if changed:
            for k in changed:
                setattr(event, k, s.validated_data[k])
            event.save(update_fields=[*changed, 'updated_at'])
            log(request, event.organizer, AdminAction.Kind.CHANGED_CREDITS, event.title)
        return Response(event_row(event))
