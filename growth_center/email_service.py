import logging
import time
import uuid
from email.utils import make_msgid

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.db import IntegrityError
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.html import strip_tags

from .email_models import (
    AudienceSegment,
    EmailAutomation,
    EmailCampaign,
    EmailSend,
    EmailSettings,
    EmailTemplate,
    PlanAnnouncement,
    plain_text_from_html,
)

logger = logging.getLogger('growth_center.email')


def site_url(request=None):
    if request is not None:
        return request.build_absolute_uri('/').rstrip('/')
    if settings.SITE_BASE_URL:
        return settings.SITE_BASE_URL
    host = settings.ALLOWED_HOSTS[0] if settings.ALLOWED_HOSTS else 'localhost'
    scheme = 'http' if settings.DEBUG else 'https'
    return f'{scheme}://{host}'


def absolute_url(path, request=None):
    if not path:
        return ''
    if path.startswith(('http://', 'https://')):
        return path
    return f'{site_url(request)}{path if path.startswith("/") else "/" + path}'


def sender_address(campaign=None):
    config = EmailSettings.load()
    name = (campaign.sender_name if campaign and campaign.sender_name else config.sender_name or 'ThemeHaven')
    email = (campaign.sender_email if campaign and campaign.sender_email else config.sender_email or settings.DEFAULT_FROM_EMAIL)
    return f'{name} <{email}>'


def _dedupe_exists(key):
    return EmailSend.objects.filter(dedupe_key=key).exists()


def deliver_email(
    subject,
    html_body,
    text_body,
    recipient,
    purpose,
    dedupe_key,
    campaign=None,
    user=None,
    reply_to=None,
):
    if _dedupe_exists(dedupe_key):
        return None, 'skipped'

    email = (recipient or '').strip().lower()
    if not email:
        return None, 'skipped'

    record = None
    try:
        record = EmailSend.objects.create(
            campaign=campaign,
            recipient=user,
            email=email,
            subject=subject,
            purpose=purpose,
            status='queued',
            dedupe_key=dedupe_key,
            tracking_key=uuid.uuid4().hex,
        )
    except IntegrityError:
        return None, 'skipped'

    html_body = html_body.replace('__TH_TRACKING_KEY__', record.tracking_key)
    config = EmailSettings.load()
    message = EmailMultiAlternatives(
        subject=subject,
        body=text_body or strip_tags(html_body),
        from_email=sender_address(campaign),
        to=[email],
        reply_to=[reply_to or config.reply_to_email] if (reply_to or config.reply_to_email) else None,
    )
    message.attach_alternative(html_body, 'text/html')

    attempts = max(1, min(5, config.retry_attempts + 1))
    last_error = ''
    for attempt in range(attempts):
        try:
            message.send(fail_silently=False)
            message_id = message.extra_headers.get('Message-ID', '') or make_msgid(domain='themehaven.in')
            record.status = 'sent'
            record.message_id = str(message_id)[:200]
            record.failure_reason = ''
            record.sent_at = timezone.now()
            record.save(update_fields=['status', 'message_id', 'failure_reason', 'sent_at'])
            logger.info('Email sent to %s for %s (%s).', email, purpose, dedupe_key)
            return record, 'sent'
        except Exception as error:
            last_error = str(error)[:1000]
            logger.warning('Email attempt %s failed for %s: %s', attempt + 1, email, last_error)
            if attempt + 1 < attempts:
                time.sleep(min(2 ** attempt, 4))

    record.status = 'failed'
    record.failure_reason = last_error
    record.save(update_fields=['status', 'failure_reason'])
    logger.error('Email failed for %s (%s): %s', email, dedupe_key, last_error)
    return record, 'failed'


def marketing_context(campaign, user, request=None, extra=None):
    config = EmailSettings.load()
    from core.auth_views import unsubscribe_token

    token = unsubscribe_token(user) if user else ''
    context = {
        'site_base_url': site_url(request),
        'brand_name': config.brand_name or 'ThemeHaven',
        'logo_url': absolute_url(config.logo_url or '/static/img/logo.png', request),
        'footer_text': config.footer_text,
        'unsubscribe_text': config.unsubscribe_text,
        'unsubscribe_url': absolute_url(f'/accounts/unsubscribe/{token}/', request) if token else '',
        'name': user.first_name if user else 'there',
        'email': user.email if user else '',
        'heading': campaign.subject,
        'subject': campaign.subject,
        'content_html': campaign.content_html or '',
        'cta_label': '',
        'cta_url': '',
        'view_online_url': '',
    }
    if extra:
        context.update(extra)
    return context


def render_campaign_html(campaign, user, request=None, extra=None):
    context = marketing_context(campaign, user, request, extra)
    if campaign.template and campaign.template.is_active:
        rendered = campaign.template.render_html(context)
    else:
        rendered = f'<h1>{context["heading"]}</h1><div>{campaign.content_html or ""}</div>'
    context['content_html'] = rendered
    return render_to_string('email/marketing/base.html', context), context


def recipients_for_campaign(campaign, recipients=None):
    if recipients is not None:
        return [user for user in recipients if getattr(user, 'is_active', False) and user.email]
    if not campaign.segment:
        return []
    return [user for user in campaign.segment.get_recipients() if _is_subscribed(user)]


def send_campaign(campaign, request=None, recipients=None, limit=None):
    if campaign.status in {'sending', 'sent'}:
        raise ValidationError('This campaign has already been sent or is currently sending.')
    if not campaign.approved_at:
        raise ValidationError('Approve the campaign before sending it to subscribers.')

    users = recipients_for_campaign(campaign, recipients)
    if limit:
        users = users[:limit]
    if not users:
        campaign.status = 'failed'
        campaign.save(update_fields=['status', 'updated_at'])
        raise ValidationError('No eligible recipients were found. Only opted-in, active subscribers are included.')

    campaign.status = 'sending'
    campaign.save(update_fields=['status', 'updated_at'])
    sent = failed = 0
    try:
        for user in users:
            if not _is_subscribed(user):
                continue
            html, _context = render_campaign_html(campaign, user, request)
            text_body = plain_text_from_html(html)
            _record, result = deliver_email(
                subject=campaign.subject,
                html_body=html,
                text_body=text_body,
                recipient=user.email,
                purpose='marketing',
                dedupe_key=f'campaign:{campaign.pk}:user:{user.pk}',
                campaign=campaign,
                user=user,
                reply_to=campaign.reply_to_email,
            )
            if result == 'sent':
                sent += 1
            elif result == 'failed':
                failed += 1
    except Exception:
        campaign.status = 'failed'
        campaign.save(update_fields=['status', 'updated_at'])
        raise

    if sent and not failed:
        campaign.status = 'sent'
    else:
        campaign.status = 'failed'
    campaign.sent_at = timezone.now() if sent else None
    campaign.save(update_fields=['status', 'sent_at', 'updated_at'])
    logger.info('Campaign %s completed: %s sent, %s failed.', campaign.campaign_key, sent, failed)
    return {'sent': sent, 'failed': failed, 'total': len(users)}


def send_test_email(campaign, user, request=None):
    html, _context = render_campaign_html(campaign, user, request)
    return deliver_email(
        subject=f'[TEST] {campaign.subject}',
        html_body=html,
        text_body=plain_text_from_html(html),
        recipient=user.email,
        purpose='test',
        dedupe_key=f'test:{campaign.pk}:{user.pk}:{uuid.uuid4().hex[:8]}',
        campaign=campaign,
        user=user,
        reply_to=campaign.reply_to_email,
    )


def send_transactional_email(subject, template, context, recipient, purpose, dedupe_key=None, user=None, request=None):
    html_body = render_to_string(template, context, request=request)
    text_body = plain_text_from_html(html_body)
    key = dedupe_key or f'transactional:{purpose}:{recipient.lower()}:{uuid.uuid4().hex}'
    return deliver_email(
        subject=subject,
        html_body=html_body,
        text_body=text_body,
        recipient=recipient,
        purpose=purpose,
        dedupe_key=key,
        user=user,
    )


def record_transactional_send(recipient, subject, purpose, status, user=None, failure_reason=''):
    sent = status == 'sent'
    return EmailSend.objects.create(
        recipient=user,
        email=recipient.lower(),
        subject=subject,
        purpose=purpose,
        status='sent' if sent else 'failed',
        failure_reason='' if sent else (failure_reason or 'Email delivery was not accepted by the email backend.'),
        dedupe_key=f'transactional:{purpose}:{recipient.lower()}:{uuid.uuid4().hex}',
        tracking_key=uuid.uuid4().hex,
        sent_at=timezone.now() if sent else None,
    )


def build_announcement_content(announcement):
    title = announcement.source_title
    description = announcement.source_description or 'Explore the latest addition to the ThemeHaven collection.'
    price = f' Starting at {announcement.price_label}.' if announcement.price_label else ''
    return (
        f'<h2>{title}</h2>'
        f'<p>{description}{price}</p>'
        f'<p><a href="{announcement.source_url}">View {title}</a></p>'
    )


def create_campaign_from_announcement(announcement, user=None, template=None, segment=None):
    if announcement.campaign_id:
        return announcement.campaign
    config = EmailSettings.load()
    template = template or config.default_template or EmailTemplate.objects.filter(kind='plan', is_active=True).first()
    campaign = EmailCampaign.objects.create(
        name=f'Announcement: {announcement.source_title}',
        subject=f'New: {announcement.source_title}',
        sender_name=config.sender_name,
        sender_email=config.sender_email,
        reply_to_email=config.reply_to_email,
        template=template,
        segment=segment or AudienceSegment.objects.filter(filter_kind='opted_in', is_active=True).first(),
        content_html=build_announcement_content(announcement),
        notes=f'Generated from {announcement.source_kind} #{announcement.source_id}. Review before sending.',
        created_by=user,
    )
    announcement.campaign = campaign
    announcement.status = 'ready'
    announcement.save(update_fields=['campaign', 'status', 'updated_at'])
    return campaign


def _is_subscribed(user):
    from core.models import CustomerProfile

    profile = CustomerProfile.objects.filter(user_id=user.pk).first()
    return bool(
        profile
        and profile.marketing_consent
        and not profile.unsubscribed_at
        and getattr(user, 'is_active', False)
        and user.email
    )


def run_automation(trigger, user=None, context=None, request=None, recipients=None):
    automations = EmailAutomation.objects.filter(trigger=trigger, is_active=True)
    for automation in automations:
        if trigger == 'welcome' and user is not None:
            if not _is_subscribed(user):
                continue
        targets = [user] if user is not None else list(recipients or [])
        if not targets and automation.segment:
            targets = list(automation.segment.get_recipients())
        for target in targets:
            template = automation.template or EmailTemplate.objects.filter(kind='welcome' if trigger == 'welcome' else 'custom', is_active=True).first()
            if not template:
                continue
            base_context = {
                'name': target.first_name or 'there',
                'heading': automation.subject or automation.name,
                'content_html': (context or {}).get('content_html', (context or {}).get('content', '')),
                'cta_label': (context or {}).get('cta_label', 'Explore ThemeHaven'),
                'cta_url': absolute_url((context or {}).get('cta_url', '/'), request),
            }
            base_context.update(context or {})
            html = render_to_string('email/marketing/base.html', {
                'site_base_url': site_url(request),
                'brand_name': EmailSettings.load().brand_name or 'ThemeHaven',
                'logo_url': absolute_url('/static/img/logo.png', request),
                'footer_text': EmailSettings.load().footer_text,
                'unsubscribe_text': '',
                'unsubscribe_url': '',
                'subject': automation.subject or automation.name,
                'preview_text': '',
                'name': base_context['name'],
                'heading': base_context['heading'],
                'content_html': template.render_html(base_context),
                'cta_label': base_context.get('cta_label', ''),
                'cta_url': base_context.get('cta_url', ''),
            })
            deliver_email(
                subject=automation.subject or automation.name,
                html_body=html,
                text_body=plain_text_from_html(html),
                recipient=target.email,
                purpose='transactional' if trigger in {'welcome', 'account'} else 'marketing',
                dedupe_key=f'automation:{automation.pk}:user:{target.pk}',
                user=target,
            )
        automation.last_run_at = timezone.now()
        automation.save(update_fields=['last_run_at', 'updated_at'])


def send_scheduled_campaigns(request=None, limit=None):
    due = EmailCampaign.objects.filter(status='scheduled', scheduled_at__lte=timezone.now()).order_by('scheduled_at')
    results = []
    for campaign in due[:limit] if limit else due:
        try:
            results.append((campaign.campaign_key, send_campaign(campaign, request=request)))
        except ValidationError as error:
            logger.warning('Scheduled campaign %s skipped: %s', campaign.campaign_key, error)
            results.append((campaign.campaign_key, {'error': str(error)}))
    return results


def track_open(tracking_key):
    record = EmailSend.objects.filter(tracking_key=tracking_key).first()
    if record and record.opened_at is None:
        record.opened_at = timezone.now()
        record.save(update_fields=['opened_at'])
    return record


def track_click(tracking_key):
    record = EmailSend.objects.filter(tracking_key=tracking_key).first()
    if record and record.clicked_at is None:
        record.clicked_at = timezone.now()
        record.save(update_fields=['clicked_at'])
    return record
