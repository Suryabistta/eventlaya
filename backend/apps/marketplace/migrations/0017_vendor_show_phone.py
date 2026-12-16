from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('marketplace', '0016_hide_price'),
    ]

    operations = [
        migrations.AddField(
            model_name='vendorprofile',
            name='show_phone',
            field=models.BooleanField(default=False, help_text='Show the phone number on the public page'),
        ),
    ]
