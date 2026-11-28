from django.db import migrations


def populate_profiles(apps, schema_editor):
    User = apps.get_model('auth', 'User')
    CustomerProfile = apps.get_model('core', 'CustomerProfile')

    for user in User.objects.all().order_by('pk'):
        if CustomerProfile.objects.filter(user_id=user.pk).exists():
            continue
        email = (user.email or f'user{user.pk}@themehaven.local').strip().lower()
        if CustomerProfile.objects.filter(email__iexact=email).exclude(user_id=user.pk).exists():
            local, _, domain = email.partition('@')
            email = f'{local}+user{user.pk}@{domain or "themehaven.local"}'
        CustomerProfile.objects.create(
            user_id=user.pk,
            email=email,
            source='admin' if user.is_superuser or user.is_staff else 'signup',
            marketing_consent=False,
        )


class Migration(migrations.Migration):
    dependencies = [
        ('core', '0009_customerprofile'),
    ]

    operations = [
        migrations.RunPython(populate_profiles, migrations.RunPython.noop),
    ]
