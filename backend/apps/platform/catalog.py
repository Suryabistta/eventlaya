"""Cities and banners: public read (live only), superadmin create/update/delete. ?all=1 as superadmin includes hidden ones."""
from django.db.models import Q
from django.utils import timezone
from rest_framework import permissions, serializers, viewsets
from rest_framework.response import Response
from rest_framework.views import APIView

from django.db.models import Count, OuterRef, Subquery
from django.utils.text import slugify
from rest_framework import status

from .models import Banner, City, EventCategory, HomePageContent, SiteBranding
from .views import IsSuperadmin


class CitySerializer(serializers.ModelSerializer):
    def validate_name(self, value):
        value = value.strip()
        clash = City.objects.filter(name__iexact=value)
        if self.instance:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise serializers.ValidationError('That city is already in the list.')
        return value

    class Meta:
        model = City
        fields = ['id', 'name', 'province', 'order', 'is_active']


class ReadPublicWriteSuperadmin(permissions.BasePermission):
    def has_permission(self, request, view):
        return request.method in permissions.SAFE_METHODS or IsSuperadmin().has_permission(request, view)


def include_inactive(request):
    return request.query_params.get('all') == '1' and IsSuperadmin().has_permission(request, None)


class CityViewSet(viewsets.ModelViewSet):
    serializer_class = CitySerializer
    permission_classes = [ReadPublicWriteSuperadmin]
    pagination_class = None

    def get_queryset(self):
        qs = City.objects.all()
        return qs if include_inactive(self.request) or self.action != 'list' else qs.filter(is_active=True)


def safe_url(value, field):
    """Site paths or https links only (no javascript:, data: and the like)."""
    value = (value or '').strip()
    if value and not (value.startswith('/') and not value.startswith('//') or value.startswith('https://') or value.startswith('http://')):
        raise serializers.ValidationError(f'{field} must be a link starting with / or https://.')
    return value


class BannerSerializer(serializers.ModelSerializer):
    def validate_image_mobile(self, value):
        return safe_url(value, 'Phone image')

    def validate_image(self, value):
        if not (value or '').strip():
            raise serializers.ValidationError('Upload an image.')
        return safe_url(value, 'Image')

    def validate_link(self, value):
        return safe_url(value, 'Link')

    def validate(self, attrs):
        starts = attrs.get('starts_at', getattr(self.instance, 'starts_at', None))
        ends = attrs.get('ends_at', getattr(self.instance, 'ends_at', None))
        if starts and ends and ends <= starts:
            raise serializers.ValidationError({'ends_at': 'The end must be after the start.'})
        return attrs

    class Meta:
        model = Banner
        fields = ['id', 'placement', 'image', 'image_mobile', 'title', 'link', 'order', 'is_active', 'starts_at', 'ends_at']


class BannerViewSet(viewsets.ModelViewSet):
    """GET ?placement=marketplace → live slides. The `banners` module switch is enforced by ModuleAccessMiddleware."""
    serializer_class = BannerSerializer
    permission_classes = [ReadPublicWriteSuperadmin]
    pagination_class = None

    def get_queryset(self):
        qs = Banner.objects.all()
        placement = self.request.query_params.get('placement')
        if placement:
            qs = qs.filter(placement=placement)
        if self.action != 'list' or include_inactive(self.request):
            return qs
        now = timezone.now()
        return qs.filter(is_active=True).filter(Q(starts_at__isnull=True) | Q(starts_at__lte=now)).filter(
            Q(ends_at__isnull=True) | Q(ends_at__gt=now)
        )


class SiteBrandingSerializer(serializers.ModelSerializer):
    def validate_logo(self, value):
        return safe_url(value, 'Logo')

    def validate_logo_white(self, value):
        return safe_url(value, 'Logo')

    def validate_icon(self, value):
        return safe_url(value, 'Icon')

    def validate_app_logo(self, value):
        return safe_url(value, 'App logo')

    class Meta:
        model = SiteBranding
        fields = ['logo', 'logo_white', 'icon', 'app_logo', 'updated_at']
        read_only_fields = ['updated_at']


class SiteBrandingView(APIView):
    """GET (public) / PATCH (superadmin) /api/platform/site-branding/: the site logo."""

    permission_classes = [ReadPublicWriteSuperadmin]

    def get(self, request):
        return Response(SiteBrandingSerializer(SiteBranding.load()).data)

    def patch(self, request):
        s = SiteBrandingSerializer(SiteBranding.load(), data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        s.save()
        return Response(s.data)


MAX_HOME_BYTES = 200_000


def _unsafe_strings(value):
    """Every string inside the home page content that could run script when used as a link."""
    if isinstance(value, dict):
        for v in value.values():
            yield from _unsafe_strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _unsafe_strings(v)
    elif isinstance(value, str) and value.strip().lower().startswith(('javascript:', 'data:', 'vbscript:')):
        yield value


class HomePageContentView(APIView):
    """GET (public) / PUT (superadmin) /api/platform/home-content/: the editable home page."""

    permission_classes = [ReadPublicWriteSuperadmin]

    def get(self, request):
        c = HomePageContent.load()
        return Response({'data': c.data, 'updated_at': c.updated_at})

    def put(self, request):
        import json
        data = request.data.get('data')
        if not isinstance(data, dict):
            return Response({'error': 'Send the page content as an object.'}, status=400)
        if len(json.dumps(data)) > MAX_HOME_BYTES:
            return Response({'error': 'The page content is too large.'}, status=400)
        if any(True for _ in _unsafe_strings(data)):
            return Response({'error': 'Links must start with https://, / or mailto:.'}, status=400)
        c = HomePageContent.load()
        c.data = data
        c.save()
        return Response({'data': c.data, 'updated_at': c.updated_at})


class EventCategorySerializer(serializers.ModelSerializer):
    events_count = serializers.IntegerField(read_only=True, default=0)

    def validate_name(self, value):
        value = value.strip()
        clash = EventCategory.objects.filter(name__iexact=value)
        if self.instance:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise serializers.ValidationError('That event type is already in the list.')
        return value

    def create(self, validated_data):
        base = slugify(validated_data['name'])[:36] or 'type'
        slug, n = base, 2
        while slug == 'other' or EventCategory.objects.filter(slug=slug).exists():
            slug, n = f'{base}-{n}', n + 1
        return EventCategory.objects.create(slug=slug, **validated_data)

    class Meta:
        model = EventCategory
        fields = ['id', 'name', 'slug', 'order', 'is_active', 'events_count']
        read_only_fields = ['slug']


class EventCategoryViewSet(viewsets.ModelViewSet):
    """GET (public, active only; superadmin ?all=1) and superadmin CRUD of event types."""

    serializer_class = EventCategorySerializer
    permission_classes = [ReadPublicWriteSuperadmin]
    pagination_class = None

    def get_queryset(self):
        from apps.events.models import Event
        used = Event.objects.filter(category=OuterRef('slug')).values('category').annotate(n=Count('id')).values('n')
        qs = EventCategory.objects.annotate(events_count=Subquery(used))
        return qs if include_inactive(self.request) or self.action != 'list' else qs.filter(is_active=True)

    def destroy(self, request, *args, **kwargs):
        from apps.events.models import Event
        cat = self.get_object()
        n = Event.objects.filter(category=cat.slug).count()
        if n:
            return Response({'error': f'{n} event{"s" if n != 1 else ""} use this type. Hide it instead, or change those events first.'},
                            status=status.HTTP_409_CONFLICT)
        cat.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
