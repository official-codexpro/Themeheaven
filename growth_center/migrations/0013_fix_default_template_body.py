from django.db import migrations

from growth_center.email_models import build_default_template_body


def fix_default_templates(apps, schema_editor):
    EmailTemplate = apps.get_model('growth_center', 'EmailTemplate')
    for template in EmailTemplate.objects.filter(template_key__startswith='DEFAULT-'):
        kind = template.template_key.replace('DEFAULT-', '').lower()
        template.html_body = build_default_template_body(kind)
        template.save(update_fields=['html_body', 'updated_at'])


class Migration(migrations.Migration):
    dependencies = [
        ('growth_center', '0012_seed_email_defaults'),
    ]

    operations = [
        migrations.RunPython(fix_default_templates, migrations.RunPython.noop),
    ]
