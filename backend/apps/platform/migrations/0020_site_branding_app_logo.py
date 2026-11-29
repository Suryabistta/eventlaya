from django.db import migrations, models


def copy_site_logo(apps, schema_editor):
    """The app showed the site logo until now, so start the app logo from it (nothing changes until the superadmin
    uploads a different one)."""
    SiteBranding = apps.get_model('platform', 'SiteBranding')
    for b in SiteBranding.objects.exclude(logo=''):
        b.app_logo = b.logo
        b.save(update_fields=['app_logo'])


class Migration(migrations.Migration):

    dependencies = [
        ('platform', '0019_site_branding_icon'),
    ]

    operations = [
        migrations.AddField(
            model_name='sitebranding',
            name='app_logo',
            field=models.CharField(blank=True, help_text='Image URL from /api/uploads/ for the mobile app (wide, transparent PNG)', max_length=500),
        ),
        migrations.RunPython(copy_site_logo, migrations.RunPython.noop),
    ]
