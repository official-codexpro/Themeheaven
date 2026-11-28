from django.db import migrations

from growth_center.email_models import DEFAULT_TEMPLATES, build_default_template_body

SUBJECTS = {
    'welcome': 'Welcome to ThemeHaven',
    'plan': 'A new plan is live at ThemeHaven',
    'product': 'A new product is available at ThemeHaven',
    'promotional': 'A special update from ThemeHaven',
    'newsletter': 'The latest from ThemeHaven',
    'transactional': 'An update about your ThemeHaven account',
    'custom': 'An update from ThemeHaven',
}


def seed_defaults(apps, schema_editor):
    EmailTemplate = apps.get_model('growth_center', 'EmailTemplate')
    AudienceSegment = apps.get_model('growth_center', 'AudienceSegment')
    EmailAutomation = apps.get_model('growth_center', 'EmailAutomation')
    EmailSettings = apps.get_model('growth_center', 'EmailSettings')

    templates = {}
    for kind, name in DEFAULT_TEMPLATES:
        template, _created = EmailTemplate.objects.get_or_create(
            template_key=f'DEFAULT-{kind.upper()}',
            defaults={
                'name': name,
                'kind': kind,
                'subject': SUBJECTS[kind],
                'html_body': build_default_template_body(kind),
                'text_body': '',
                'is_active': True,
            },
        )
        templates[kind] = template

    AudienceSegment.objects.get_or_create(
        segment_key='DEFAULT-OPTED-IN',
        defaults={
            'name': 'All opted-in subscribers',
            'description': 'Active registered users who explicitly opted in to email updates.',
            'filter_kind': 'opted_in',
            'product_kind': 'any',
            'is_active': True,
        },
    )
    EmailAutomation.objects.get_or_create(
        automation_key='DEFAULT-WELCOME',
        defaults={
            'name': 'Welcome email',
            'trigger': 'welcome',
            'template': templates['welcome'],
            'subject': SUBJECTS['welcome'],
            'is_active': True,
        },
    )
    EmailSettings.objects.get_or_create(
        pk=1,
        defaults={'default_template': templates['plan']},
    )


def remove_defaults(apps, schema_editor):
    EmailTemplate = apps.get_model('growth_center', 'EmailTemplate')
    AudienceSegment = apps.get_model('growth_center', 'AudienceSegment')
    EmailAutomation = apps.get_model('growth_center', 'EmailAutomation')
    EmailSettings = apps.get_model('growth_center', 'EmailSettings')
    EmailAutomation.objects.filter(automation_key='DEFAULT-WELCOME').delete()
    AudienceSegment.objects.filter(segment_key='DEFAULT-OPTED-IN').delete()
    EmailSettings.objects.filter(pk=1).delete()
    EmailTemplate.objects.filter(template_key__startswith='DEFAULT-').delete()


class Migration(migrations.Migration):
    dependencies = [
        ('growth_center', '0011_audiencesegment_emailtemplate_emailsettings_and_more'),
    ]

    operations = [
        migrations.RunPython(seed_defaults, remove_defaults),
    ]
