from django.db import migrations, models

# Kept here (not imported from apps.accounts.modules) so the migration never changes after it ships.
MODULE = ('temp_staff', 'Event-only staff', 'Temporary gate staff: their sign-in stops by itself when their event '
          'ends, or at a time the organizer picks. Requires Gate Staff & Team.', 'Timer', 26)
ROLES = ['superadmin', 'organizer', 'staff', 'attendee', 'vendor']
ON_FOR = {'superadmin', 'organizer'}


def seed(apps, schema_editor):
    PlatformModule = apps.get_model('accounts', 'PlatformModule')
    RoleModulePermission = apps.get_model('accounts', 'RoleModulePermission')
    slug, name, description, icon, order = MODULE
    module, _ = PlatformModule.objects.get_or_create(
        slug=slug, defaults={'name': name, 'description': description, 'icon': icon, 'order': order, 'is_globally_enabled': True},
    )
    for role in ROLES:
        on = role in ON_FOR
        manager = role in ('superadmin', 'organizer')
        RoleModulePermission.objects.get_or_create(
            role=role, module=module,
            defaults={'can_view': on, 'can_create': manager, 'can_edit': manager, 'can_delete': role == 'superadmin', 'is_enabled': on},
        )


class Migration(migrations.Migration):
    dependencies = [('accounts', '0025_phone_verification')]
    operations = [
        migrations.AddField(
            model_name='user',
            name='staff_access_until',
            field=models.DateTimeField(blank=True, help_text='Temporary staff only: they cannot sign in after this time.', null=True),
        ),
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
