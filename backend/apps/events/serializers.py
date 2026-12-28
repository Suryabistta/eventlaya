from django.conf import settings
from django.utils import timezone
from rest_framework import serializers
from .models import Event, EventTicket, GateScanLog

class EventTicketSerializer(serializers.ModelSerializer):
    promo_code = serializers.SerializerMethodField()
    gate_note = serializers.SerializerMethodField()
    order_reference = serializers.CharField(source='order.reference', default=None, read_only=True)
    payment = serializers.SerializerMethodField()
    seat_number = serializers.SerializerMethodField()
    pass_layout = serializers.CharField(source='event.ticket_layout', read_only=True)

    class Meta:
        model = EventTicket
        fields = [
            'id', 'ticket_number', 'qr_token', 'attendee_name',
            'attendee_email', 'attendee_phone', 'status',
            'is_attended', 'first_check_in', 'last_activity', 'created_at',
            'ticket_type', 'ticket_type_name', 'price', 'promo_code', 'gate_note',
            'order_reference', 'guest_number', 'payment', 'seat_number', 'pass_layout', 'bib_number',
        ]

    def to_representation(self, obj):
        data = super().to_representation(obj)
        # Guest tags and host notes are for organizers and gate staff only (context staff=True)
        if self.context.get('staff'):
            data['guest_tags'] = obj.guest_tags
            data['host_note'] = obj.host_note
            data['contact_phone'] = obj.contact_phone
        return data

    def get_seat_number(self, obj):
        """Attendee-facing by default; organizer and gate views pass context={'staff': True}."""
        from .seats import visible_seat
        return visible_seat(obj, staff=self.context.get('staff', False))

    def get_payment(self, obj):
        """How the order was / will be paid: {method, status, provider, reference, amount, paid_at, label}."""
        return obj.order.payment_info() if obj.order_id else None

    def get_promo_code(self, obj):
        return obj.promo_code.code if obj.promo_code_id else None

    def get_gate_note(self, obj):
        return obj.ticket_type.gate_note if obj.ticket_type_id else ''
        read_only_fields = ['id', 'ticket_number', 'qr_token', 'created_at']


class GateScanLogSerializer(serializers.ModelSerializer):
    ticket_number = serializers.CharField(source='ticket.ticket_number', read_only=True)
    attendee_name = serializers.CharField(source='ticket.attendee_name', read_only=True)
    ticket_id = serializers.UUIDField(source='ticket.id', read_only=True)
    gate_id = serializers.UUIDField(read_only=True, allow_null=True)
    # Who scanned: staff member's name (or mobile / email), the organizer, or '' for older rows
    scanned_by_name = serializers.SerializerMethodField()

    class Meta:
        model = GateScanLog
        fields = [
            'id', 'ticket_id', 'ticket_number', 'attendee_name', 'scan_type',
            'result', 'gate_id', 'gate_name', 'scanned_by_name', 'device_info', 'scanned_at'
        ]

    def get_scanned_by_name(self, obj):
        from apps.accounts.team import member_label
        return member_label(obj.scanned_by) if obj.scanned_by_id else ''


from django.utils.text import slugify


def validate_event_category(value, instance=None):
    """An active event type from Admin → Cities & categories; an event may keep the type it already has."""
    from apps.platform.models import EventCategory
    value = (value or '').strip() or Event.Category.OTHER
    if value == Event.Category.OTHER or (instance is not None and value == instance.category):
        return value
    if not EventCategory.objects.filter(slug=value, is_active=True).exists():
        raise serializers.ValidationError('Pick an event type from the list.')
    return value


def category_labels(serializer):
    """{slug: name} of every event type, loaded once per response (lists serialize many events)."""
    from apps.platform.models import EventCategory
    root = serializer.root
    if not hasattr(root, '_category_labels'):
        root._category_labels = dict(EventCategory.objects.values_list('slug', 'name'))
    return root._category_labels


class EventSerializer(serializers.ModelSerializer):
    registered_count = serializers.IntegerField(read_only=True)
    checked_in_count = serializers.IntegerField(read_only=True)
    organizer_name = serializers.CharField(source='organizer.organization_name', read_only=True)
    organizer_verified = serializers.BooleanField(source='organizer.is_verified', read_only=True)
    parent_title = serializers.CharField(source='parent.title', read_only=True, default=None)
    registration_form_title = serializers.CharField(source='registration_form.title', read_only=True, default=None)
    slug = serializers.CharField(required=False, allow_blank=True)
    # Path of an image uploaded via /api/uploads/ (e.g. "/media/uploads/banner/…"); empty string clears the banner
    banner_url = serializers.CharField(write_only=True, required=False, allow_blank=True, allow_null=True)
    phase = serializers.SerializerMethodField()
    registration_open = serializers.SerializerMethodField()
    registration_closed_reason = serializers.SerializerMethodField()
    # Why the public can't apply right now (None = open). Organizer screens show this exact reason.
    applications_closed_reason = serializers.SerializerMethodField()
    category_name = serializers.SerializerMethodField()
    event_kind = serializers.SerializerMethodField()
    # New events ask for a phone number unless the organizer turns it off
    # Always on: every registration and application needs a mobile number (kept for older clients)
    phone_required = serializers.SerializerMethodField()

    def get_phone_required(self, obj):
        return True

    scanning_opens_at = serializers.DateTimeField(read_only=True)
    # What passes show at the bottom right now (module pass_credits): [{kind, label, name, logo}]
    pass_credits = serializers.SerializerMethodField()
    # What blank pass-credit fields fall back to, for the organizer's settings (None for anyone else)
    pass_credit_defaults = serializers.SerializerMethodField()

    pass_gates_open = serializers.SerializerMethodField()

    def get_pass_gates_open(self, obj):
        from .pass_credits import pass_gates_open
        value = pass_gates_open(obj)
        return value.isoformat() if value else None

    def get_pass_credits(self, obj):
        from .pass_credits import pass_credits
        return pass_credits(obj)

    def get_pass_credit_defaults(self, obj):
        from .pass_credits import credit_defaults
        user = getattr(self.context.get('request'), 'user', None)
        if not getattr(user, 'is_authenticated', False) or (user.id != obj.organizer_id and not user.is_superadmin):
            return None
        return credit_defaults(obj)

    def _pass_credit_attrs(self, attrs):
        """Module pass_credits off for the event's organizer: every pass-credit field keeps its saved value.
        Logos must be site paths or https links."""
        from apps.platform.catalog import safe_url
        from .pass_credits import FIELDS, credits_allowed
        sent = [f for f in FIELDS if f in attrs]
        if not sent:
            return attrs
        owner = self.instance.organizer if self.instance else getattr(self.context.get('request'), 'user', None)
        if owner is None or not credits_allowed(owner):
            for f in sent:
                attrs.pop(f)
            return attrs
        for f in sent:
            if f.endswith('_logo'):
                attrs[f] = safe_url(attrs[f], 'Logo')
            elif isinstance(attrs[f], str):
                attrs[f] = attrs[f].strip()
        return attrs

    def get_applications_closed_reason(self, obj):
        return obj.applications_closed_reason() if obj.applications_enabled else None


    class Meta:
        model = Event
        fields = [
            'id', 'organizer', 'organizer_name', 'organizer_verified', 'title', 'slug', 'description',
            'banner', 'banner_url', 'location', 'start_date', 'start_time', 'end_date', 'end_time',
            'capacity', 'status', 'allow_registration', 'registration_deadline',
            'is_paid', 'ticket_price', 'registration_form', 'registration_form_title',
            'registered_count', 'checked_in_count', 'created_at', 'updated_at',
            'tagline', 'category', 'category_name', 'event_kind', 'is_featured', 'phase', 'registration_open', 'registration_closed_reason', 'applications_closed_reason', 'hidden_by_admin', 'hidden_reason', 'listed_on_platform',
            'max_tickets_per_order', 'show_spots_left',
            'managed_by', 'managed_by_logo', 'show_managed_by', 'hide_organizer', 'managed_by_label',
            'pass_show_organizer', 'pass_organizer_style', 'pass_organizer_label', 'pass_organizer_name', 'pass_organizer_logo',
            'pass_show_managed_by', 'pass_managed_by_style', 'pass_managed_by_label', 'pass_managed_by_name', 'pass_managed_by_logo',
            'pass_credits', 'pass_credit_defaults', 'ticket_layout', 'show_seat_number', 'registration_mode', 'cta_label', 'external_register_enabled', 'external_register_url',
            'gates_open_at', 'scanning_opens_at', 'show_gates_open', 'pass_gates_open',
            'tickets_enabled', 'date_tba', 'applications_enabled', 'application_form', 'applications_close', 'application_cta', 'registration_opens',
            'phone_required', 'arrival_alerts', 'reminders_enabled', 'reminders_sms', 'bib_numbers', 'bib_start',
            'parent', 'parent_title',
        ]
        read_only_fields = ['id', 'organizer', 'is_featured', 'hidden_by_admin', 'hidden_reason', 'listed_on_platform', 'created_at', 'updated_at']
        # Open calls (registration_mode apply) have no date or venue of their own; validate() fills them in
        # Events with date and venue to be announced (date_tba) don't send them; validate() fills them in
        extra_kwargs = {'start_date': {'required': False}, 'location': {'required': False, 'allow_blank': True}}

    def validate_parent(self, parent):
        """A sub-event hangs under one of the organizer's own main events, one level deep."""
        if parent is None:
            return None
        from .sub_events import sub_events_on
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if user is None or not sub_events_on(user):
            raise serializers.ValidationError('Sub-events are turned off for your account.')
        if parent.organizer_id != (self.instance.organizer_id if self.instance else user.id) and not user.is_superadmin:
            raise serializers.ValidationError('Pick one of your own events.')
        if parent.parent_id:
            raise serializers.ValidationError('A sub-event can’t have sub-events of its own. Pick a main event.')
        if self.instance is not None:
            if parent.pk == self.instance.pk:
                raise serializers.ValidationError('An event can’t be its own main event.')
            if self.instance.sub_events.exists():
                raise serializers.ValidationError('This event has sub-events, so it can’t become a sub-event itself.')
        return parent

    def validate_hide_organizer(self, value):
        """Only a superadmin may change it; anyone else keeps the saved value."""
        user = getattr(self.context.get('request'), 'user', None)
        if getattr(user, 'is_superadmin', False):
            return value
        return self.instance.hide_organizer if self.instance else False

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # Superadmin-only setting: nobody else sees that it exists (the public page adds the link only when it's on)
        if not self._superadmin():
            data.pop('external_register_enabled', None)
            data.pop('external_register_url', None)
        return data

    def _superadmin(self):
        return getattr(getattr(self.context.get('request'), 'user', None), 'is_superadmin', False)

    def validate_external_register_enabled(self, value):
        """Only a superadmin may change it; anyone else keeps the saved value."""
        if self._superadmin():
            return value
        return self.instance.external_register_enabled if self.instance else False

    def validate_external_register_url(self, value):
        if not self._superadmin():
            return self.instance.external_register_url if self.instance else ''
        value = (value or '').strip()
        if value and not value.startswith('https://'):
            raise serializers.ValidationError('The link must start with https://.')
        return value

    def validate_managed_by_logo(self, value):
        from apps.platform.catalog import safe_url
        return safe_url(value, 'Logo')


    def validate_application_form(self, form):
        """Only the organizer's own forms."""
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        owner = self.instance.organizer_id if self.instance else getattr(user, 'id', None)
        if form and not getattr(user, 'is_superadmin', False) and form.organizer_id != owner:
            raise serializers.ValidationError('Pick one of your own forms.')
        return form

    def validate_category(self, value):
        return validate_event_category(value, self.instance)

    def get_category_name(self, obj):
        if not obj.category or obj.category == Event.Category.OTHER:
            return ''
        return category_labels(self).get(obj.category, obj.category.replace('-', ' ').title())

    def get_event_kind(self, obj):
        """Which Events sub-menu lists it: pageant (has a contest), registration (sign-up or applications only), ticketing."""
        if any(p.kind == 'contest' for p in obj.polls.all()):
            return 'pageant'
        if obj.registration_mode == 'form' or (obj.applications_enabled and not obj.tickets_enabled):
            return 'registration'
        return 'ticketing'

    def get_phase(self, obj):
        return obj.phase()

    def get_registration_open(self, obj):
        return obj.registration_closed_reason() is None

    def get_registration_closed_reason(self, obj):
        return obj.registration_closed_reason()
    def validate_banner_url(self, value):
        if not value:
            return ''
        prefix = f"{settings.MEDIA_URL}uploads/"
        if not value.startswith(prefix) or '..' in value:
            raise serializers.ValidationError('Upload the banner with the image uploader.')
        return value[len(settings.MEDIA_URL):]

    def _apply_banner(self, instance, path):
        if path is None:
            return instance
        instance.banner.name = path or None
        instance.save(update_fields=['banner'])
        return instance

    def create(self, validated_data):
        path = validated_data.pop('banner_url', None)
        return self._apply_banner(super().create(validated_data), path)

    def update(self, instance, validated_data):
        path = validated_data.pop('banner_url', None)
        return self._apply_banner(super().update(instance, validated_data), path)

    def validate(self, attrs):
        attrs = self._pass_credit_attrs(attrs)
        ext_on = attrs.get('external_register_enabled', self.instance.external_register_enabled if self.instance else False)
        ext_url = attrs.get('external_register_url', self.instance.external_register_url if self.instance else '')
        if ext_on and not ext_url:
            raise serializers.ValidationError({'external_register_url': 'Add the link the Register button should open.'})
        title = attrs.get('title') or (self.instance.title if self.instance else '')
        slug = attrs.get('slug')

        # Auto-generate and deduplicate slug if not provided or empty. On update, keep the
        # existing slug unless the client explicitly sends one (renaming must not break shared links).
        if not slug and title and (self.instance is None or 'slug' in attrs):
            base_slug = slugify(title) or 'event'
            slug = base_slug
            counter = 1
            qs = Event.objects.all()
            if self.instance:
                qs = qs.exclude(id=self.instance.id)
            while qs.filter(slug=slug).exists():
                slug = f"{base_slug}-{counter}"
                counter += 1
            attrs['slug'] = slug
        elif slug:
            # Check unique slug if provided
            qs = Event.objects.filter(slug=slug)
            if self.instance:
                qs = qs.exclude(id=self.instance.id)
            if qs.exists():
                base_slug = slug
                counter = 1
                while Event.objects.filter(slug=slug).exclude(id=getattr(self.instance, 'id', None)).exists():
                    slug = f"{base_slug}-{counter}"
                    counter += 1
                attrs['slug'] = slug

        # Stages (docs/plan-2026-11-event-journeys.md)
        get = lambda k, d=None: attrs.get(k, getattr(self.instance, k, d) if self.instance else d)  # noqa: E731
        # Gates open (Gates & scanners): must be before the event ends, or nobody could ever be scanned in
        if attrs.get('gates_open_at') and get('start_date'):
            probe = Event(start_date=get('start_date'), end_date=get('end_date'), end_time=get('end_time'))
            if attrs['gates_open_at'] >= probe.ends_at:
                raise serializers.ValidationError({'gates_open_at': 'Gates must open before the event ends.'})
        if get('applications_enabled', False):
            close = get('applications_close')
            if not close:
                raise serializers.ValidationError({'applications_close': 'Set when applications close.'})
            changed = 'applications_close' in attrs and (self.instance is None or attrs['applications_close'] != self.instance.applications_close)
            if changed and close < timezone.now():
                raise serializers.ValidationError({'applications_close': 'The closing time can’t be in the past.'})
        # Scheduled opening (module stage_schedule). "Open now" / "Close now" (allow_registration or tickets_enabled
        # sent without a new time) are the organizer taking over by hand, so they cancel the schedule.
        if attrs.get('registration_opens'):
            request = self.context.get('request')
            from apps.accounts.modules import module_enabled
            if not module_enabled('stage_schedule', getattr(request, 'user', None)):
                raise serializers.ValidationError({'registration_opens': 'Scheduled opening is not available on this plan.'})
            if get('date_tba', False):
                raise serializers.ValidationError({'registration_opens': 'Set the event date and venue before scheduling registration.'})
            changed = self.instance is None or attrs['registration_opens'] != self.instance.registration_opens
            if changed and attrs['registration_opens'] < timezone.now():
                raise serializers.ValidationError({'registration_opens': 'The opening time can’t be in the past.'})
            deadline = get('registration_deadline')
            if deadline and attrs['registration_opens'] >= deadline:
                raise serializers.ValidationError({'registration_opens': 'Registration must open before it closes.'})
        elif self.instance and 'registration_opens' not in attrs and ('allow_registration' in attrs or 'tickets_enabled' in attrs):
            attrs['registration_opens'] = None
        if get('date_tba', False) and get('tickets_enabled', True):
            raise serializers.ValidationError({'date_tba': 'Set the date and venue before turning on tickets or registration.'})
        if get('date_tba', False):
            # Date and venue to be announced: the event sorts and ends by the applications deadline meanwhile
            close = get('applications_close')
            if not close:
                raise serializers.ValidationError({'applications_close': 'Take applications, or set the event date.'})
            attrs['start_date'] = timezone.localtime(close).date()
            attrs['end_date'] = None
            attrs['start_time'] = timezone.localtime(close).time().replace(second=0, microsecond=0)
            attrs['end_time'] = None
            if not (attrs.get('location') or getattr(self.instance, 'location', '')).strip():
                attrs['location'] = 'To be announced'
        else:
            if not (attrs.get('start_date') or getattr(self.instance, 'start_date', None)):
                raise serializers.ValidationError({'start_date': 'Set the event date.'})
            if 'location' in attrs and not attrs['location'].strip() or (not self.instance and not attrs.get('location', '').strip()):
                raise serializers.ValidationError({'location': 'Enter the venue.'})

        # Date validations
        start_date = attrs.get('start_date') or (self.instance.start_date if self.instance else None)
        end_date = attrs['end_date'] if 'end_date' in attrs else (self.instance.end_date if self.instance else None)
        start_time = attrs.get('start_time') or (self.instance.start_time if self.instance else None)
        end_time = attrs.get('end_time') or (self.instance.end_time if self.instance else None)
        reg_deadline = attrs.get('registration_deadline') or (self.instance.registration_deadline if self.instance else None)

        if start_date and end_date and end_date < start_date:
            raise serializers.ValidationError({'end_date': 'End date cannot be earlier than start date.'})

        if not self.instance and start_date and start_date < timezone.localdate():
            raise serializers.ValidationError({'start_date': "New events can't start in the past."})

        if start_date and end_date and start_date == end_date:
            if start_time and end_time and end_time <= start_time:
                raise serializers.ValidationError({'end_time': 'End time must be after start time on the same date.'})

        if reg_deadline:
            last_date = end_date or start_date
            if last_date and reg_deadline.date() > last_date:
                raise serializers.ValidationError({'registration_deadline': 'Registration deadline cannot be after the event end date.'})

        max_per_order = attrs.get('max_tickets_per_order')
        if max_per_order is not None and not (1 <= max_per_order <= 50):
            raise serializers.ValidationError({'max_tickets_per_order': 'Allow between 1 and 50 tickets per order.'})

        # Capacity validation
        capacity = attrs.get('capacity', getattr(self.instance, 'capacity', 0))
        if capacity < 0:
            raise serializers.ValidationError({'capacity': 'Capacity cannot be a negative number.'})

        # Paid vs Free validation
        is_paid = attrs.get('is_paid', getattr(self.instance, 'is_paid', False))
        ticket_price = attrs.get('ticket_price', getattr(self.instance, 'ticket_price', 0))
        if is_paid and float(ticket_price) <= 0:
            raise serializers.ValidationError({'ticket_price': 'Paid events must specify a ticket price greater than 0.'})
        elif not is_paid:
            attrs['ticket_price'] = 0.00

        return attrs


class EventFundingSerializer(serializers.ModelSerializer):
    total_funding = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    total_expenses = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    net_balance = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)

    class Meta:
        from .models import EventFunding
        model = EventFunding
        fields = [
            'id', 'event', 'target_budget', 'sponsorship_raised',
            'ticket_sales_revenue', 'grants_donations', 'total_funding',
            'expense_venue', 'expense_catering', 'expense_production',
            'expense_marketing', 'expense_prizes_gifts', 'expense_logistics',
            'total_expenses', 'net_balance', 'updated_at'
        ]
        read_only_fields = ['id', 'updated_at']


class EventTaskSerializer(serializers.ModelSerializer):
    event_title = serializers.CharField(source='event.title', read_only=True, default=None)
    assigned_email = serializers.CharField(source='assigned_to.email', read_only=True, default='')

    class Meta:
        from .models import EventTask
        model = EventTask
        fields = [
            'id', 'organizer', 'event', 'event_title', 'title', 'description',
            'assigned_to', 'assigned_email', 'assigned_name', 'assignee_email', 'status',
            'priority', 'category', 'due_date', 'due_time', 'created_at', 'updated_at'
        ]
        read_only_fields = ['id', 'organizer', 'created_at', 'updated_at']
        extra_kwargs = {'event': {'required': False, 'allow_null': True}}

    def validate_event(self, event):
        """Organizers can only link tasks to their own events."""
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if event and user and not getattr(user, 'is_superadmin', False) and event.organizer_id != user.id:
            raise serializers.ValidationError('You can only link tasks to your own events.')
        return event


from .models import EventGate, StaffGateAssignment


class EventGateSerializer(serializers.ModelSerializer):
    class Meta:
        model = EventGate
        fields = ['id', 'event', 'name', 'kind', 'is_vip', 'is_active', 'order', 'created_at']
        read_only_fields = ['id', 'event', 'created_at']

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError('Give the gate a name.')
        event = self.context.get('event') or (self.instance.event if self.instance else None)
        qs = EventGate.objects.filter(event=event, name__iexact=value)
        if self.instance:
            qs = qs.exclude(id=self.instance.id)
        if event is not None and qs.exists():
            raise serializers.ValidationError(f'A gate called "{value}" already exists for this event.')
        return value


def assignment_data(a):
    from apps.accounts.team import public_email
    until = a.staff.staff_access_until
    return {
        'id': str(a.id),
        'staff_id': str(a.staff.id),
        'staff_name': a.staff.get_full_name() or public_email(a.staff.email) or a.staff.phone or a.staff.username,
        'staff_email': public_email(a.staff.email),
        'staff_phone': a.staff.phone,
        # Temporary staff (module temp_staff): when their sign-in stops; None for long-term team members
        'staff_access_until': until.isoformat() if until else None,
        'staff_access_ended': a.staff.staff_access_ended(),
        'gate_id': str(a.gate_id) if a.gate_id else None,
        'gate_name': a.gate.name if a.gate_id else a.gate_name,
        'gate': {'id': str(a.gate.id), 'name': a.gate.name, 'kind': a.gate.kind, 'is_vip': a.gate.is_vip} if a.gate_id else None,
        'is_active': a.is_active,
        'created_at': a.created_at.isoformat(),
    }


# ---------- Public event page content ----------

from django.db import transaction
from .models import EventAgendaItem, EventSpeaker, EventFAQ


class EventAgendaItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = EventAgendaItem
        fields = ['id', 'day', 'start_time', 'end_time', 'title', 'description', 'location', 'speaker_names', 'order']
        read_only_fields = ['id']

    def validate(self, attrs):
        if attrs.get('end_time') and attrs.get('start_time') and attrs['end_time'] <= attrs['start_time']:
            raise serializers.ValidationError({'end_time': 'End time must be after the start time.'})
        return attrs


class EventSpeakerSerializer(serializers.ModelSerializer):
    class Meta:
        model = EventSpeaker
        fields = ['id', 'name', 'role', 'organization', 'photo_url', 'bio', 'order']
        read_only_fields = ['id']

    def validate_photo_url(self, value):
        value = (value or '').strip()
        if value and not (value.startswith(f'{settings.MEDIA_URL}uploads/') or value.startswith('https://')):
            raise serializers.ValidationError('Upload the photo with the image uploader.')
        if '..' in value:
            raise serializers.ValidationError('That photo address is not allowed.')
        return value


class EventFAQSerializer(serializers.ModelSerializer):
    class Meta:
        model = EventFAQ
        fields = ['id', 'question', 'answer', 'order']
        read_only_fields = ['id']


class EventPageSerializer(serializers.ModelSerializer):
    """Organizer editor for the public event page. Lists are replaced as a whole."""

    agenda = EventAgendaItemSerializer(many=True, required=False)
    speakers = EventSpeakerSerializer(many=True, required=False)
    faqs = EventFAQSerializer(many=True, required=False)

    class Meta:
        model = Event
        fields = ['tagline', 'category', 'highlights', 'contact_email', 'contact_phone', 'map_query', 'terms', 'speakers_label', 'agenda', 'speakers', 'faqs']

    def validate_category(self, value):
        return validate_event_category(value, self.instance)

    def validate_highlights(self, value):
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise serializers.ValidationError('Highlights must be a list of short texts.')
        cleaned = [v.strip() for v in value if v.strip()]
        if len(cleaned) > 12:
            raise serializers.ValidationError('Keep it to 12 highlights or fewer.')
        if any(len(v) > 120 for v in cleaned):
            raise serializers.ValidationError('Each highlight must be 120 characters or fewer.')
        return cleaned

    def validate_agenda(self, value):
        if len(value) > 100:
            raise serializers.ValidationError('A schedule can have up to 100 items.')
        return value

    def validate_speakers(self, value):
        if len(value) > 60:
            raise serializers.ValidationError('An event page can list up to 60 speakers.')
        return value

    def validate_faqs(self, value):
        if len(value) > 40:
            raise serializers.ValidationError('An event page can have up to 40 questions.')
        return value

    @transaction.atomic
    def update(self, instance, validated_data):
        lists = {
            'agenda': (EventAgendaItem, validated_data.pop('agenda', None)),
            'speakers': (EventSpeaker, validated_data.pop('speakers', None)),
            'faqs': (EventFAQ, validated_data.pop('faqs', None)),
        }
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        for related, (model, items) in lists.items():
            if items is None:
                continue
            getattr(instance, related).all().delete()
            model.objects.bulk_create([model(event=instance, **{**item, 'order': i}) for i, item in enumerate(items)])
        return instance
