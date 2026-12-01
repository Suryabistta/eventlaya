"""Credits on passes (module pass_credits): "Organised by <organizer>" and "Managed by <partner>" at the bottom of the
attendee's pass, under the payment line. The organizer switches each one on per event (Tickets → On the pass) and
picks how it looks: a logo or text, with its own wording, name and logo for the pass. Anything left blank falls back
to the organizer's profile (or approved white-label brand) and the event's partner credit (managed_by_*)."""
from apps.accounts.modules import module_enabled

MODULE = 'pass_credits'
# Field prefix on Event for each credit, in the order they appear on the pass
KINDS = ('organizer', 'managed_by')
FIELDS = tuple(f'pass_{part}' for part in ('show_organizer', 'show_managed_by')) + tuple(
    f'pass_{kind}_{part}' for kind in KINDS for part in ('style', 'label', 'name', 'logo'))


def organizer_credit(org):
    """{name, logo, verified} for the organizer as the public event page shows them: the white-label brand once the
    platform approved it, else the organization name and the logo uploaded in their profile."""
    from apps.platform.models import WhiteLabelRequest
    approved = WhiteLabelRequest.approved_for(org) is not None
    branding = getattr(org, 'tenant_branding', None) if approved else None
    return {
        'name': (branding.brand_name if branding and branding.brand_name else None)
        or org.organization_name or org.get_full_name() or org.username,
        'logo': (branding.brand_logo if branding and branding.brand_logo else None) or (org.avatar.url if org.avatar else None),
        'verified': org.is_verified,
    }


def pass_gates_open(event):
    """The gates-open time attendees see on passes, or None: only when the organizer set one and chose to show it."""
    return event.gates_open_at if event.show_gates_open and event.gates_open_at else None


def credits_allowed(organizer):
    """The module is on for this organizer (global switch and their role)."""
    return module_enabled(MODULE, organizer)


def credit_defaults(event):
    """What each credit shows when its pass fields are blank: {kind: {label, name, logo}}."""
    org = organizer_credit(event.organizer)
    return {
        'organizer': {'label': 'Organised by', 'name': org['name'], 'logo': org['logo']},
        'managed_by': {'label': (event.managed_by_label or '').strip() or 'Managed by',
                       'name': (event.managed_by or '').strip(), 'logo': event.managed_by_logo or None},
    }


def _credit(event, kind, default):
    """{kind, label, name, logo} for one credit, or None when there is nothing to show. logo is None for the text
    style, and when there is no logo (the pass then shows the name)."""
    def own(part):
        return (getattr(event, f'pass_{kind}_{part}') or '').strip()

    name = own('name') or default['name']
    logo = (own('logo') or default['logo'] or None) if getattr(event, f'pass_{kind}_style') == 'logo' else None
    if not name and not logo:
        return None
    return {'kind': kind, 'label': own('label') or default['label'], 'name': name, 'logo': logo}


def pass_credits(event):
    """[{kind, label, name, logo}] to show at the bottom of this event's passes; [] when none is switched on.

    The organizer credit follows the superadmin's hide_organizer (a hidden organizer stays hidden on the pass too)."""
    show = {'organizer': event.pass_show_organizer and not event.hide_organizer, 'managed_by': event.pass_show_managed_by}
    if not any(show.values()) or not credits_allowed(event.organizer):
        return []
    defaults = credit_defaults(event)
    credits = [_credit(event, kind, defaults[kind]) for kind in KINDS if show[kind]]
    return [c for c in credits if c]
