from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver
from django.utils import timezone

from products.models import ExcelDashboard, WordPressTheme

from .email_models import PlanAnnouncement


def _remember_previous_active(sender, instance, **kwargs):
    instance._themehaven_previous_active = None
    if not instance.pk:
        return
    previous = sender.objects.filter(pk=instance.pk).values_list('is_active', flat=True).first()
    instance._themehaven_previous_active = previous


def _create_announcement(sender, instance, created, **kwargs):
    was_active = getattr(instance, '_themehaven_previous_active', None)
    if not instance.is_active or (not created and was_active):
        return

    kind = 'wordpress' if sender is WordPressTheme else 'excel'
    description = (instance.short_description or '').strip()
    PlanAnnouncement.objects.get_or_create(
        source_key=f'{kind}:{instance.pk}',
        defaults={
            'source_kind': kind,
            'source_id': instance.pk,
            'source_slug': instance.slug,
            'source_title': instance.title,
            'source_description': description,
            'source_url': f'/products/{kind}/{instance.slug}/',
            'price_label': instance.display_price_label,
            'published_at': timezone.now(),
        },
    )


for model in (WordPressTheme, ExcelDashboard):
    pre_save.connect(_remember_previous_active, sender=model, dispatch_uid=f'themehaven_{model.__name__}_pre_save')
    post_save.connect(_create_announcement, sender=model, dispatch_uid=f'themehaven_{model.__name__}_post_save')


@receiver(post_save, sender=PlanAnnouncement)
def prepare_announcement_campaign(sender, instance, created, **kwargs):
    if not created:
        return
    from .email_service import create_campaign_from_announcement

    create_campaign_from_announcement(instance)
