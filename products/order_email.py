import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

from core.models import FooterSettings

logger = logging.getLogger(__name__)


def _site_url(request):
    if request is not None:
        return request.build_absolute_uri('/').rstrip('/')
    return (getattr(settings, 'SITE_BASE_URL', '') or 'https://themehaven.in').rstrip('/')


def _notification_recipients():
    recipients = []
    footer = FooterSettings.load()
    if footer.contact_email:
        recipients.append(footer.contact_email)

    try:
        from growth_center.email_models import EmailSettings

        email_settings = EmailSettings.load()
        candidate = email_settings.reply_to_email or email_settings.sender_email
        if candidate and candidate != settings.DEFAULT_FROM_EMAIL:
            recipients.append(candidate)
    except Exception:
        logger.exception('Could not load email settings for order notification.')

    for admin_email in get_user_model().objects.filter(
        is_superuser=True,
    ).exclude(email='').values_list('email', flat=True):
        recipients.append(admin_email)

    return list(dict.fromkeys(recipients))


def _header_value(value):
    return ' '.join(str(value or '').split())


def _reply_address():
    try:
        from growth_center.email_models import EmailSettings

        return EmailSettings.load().reply_to_email or settings.DEFAULT_FROM_EMAIL
    except Exception:
        return settings.DEFAULT_FROM_EMAIL


def _context(order, site_url):
    return {
        'order': order,
        'items': order.items.all(),
        'order_url': f'{site_url}/checkout/success/{order.reference}/',
    }


def _send(subject, template_name, context, recipients, reply_to=None):
    text_body = render_to_string(f'email/transactional/{template_name}.txt', context)
    html_body = render_to_string(f'email/transactional/{template_name}.html', context)
    message = EmailMultiAlternatives(
        subject,
        text_body,
        settings.DEFAULT_FROM_EMAIL,
        recipients,
        reply_to=reply_to,
    )
    message.attach_alternative(html_body, 'text/html')
    try:
        return message.send(fail_silently=False) > 0
    except Exception:
        logger.exception('Could not send ThemeHaven order email.')
        return False


def send_order_notifications(order, request=None):
    context = _context(order, _site_url(request))
    sent_owner = False
    sent_customer = False

    reference = order.reference.hex[:8].upper()
    customer_name = _header_value(order.full_name)
    recipients = _notification_recipients()
    if recipients:
        sent_owner = _send(
            f'New ThemeHaven order {reference} — {customer_name}',
            'order_notification',
            context,
            recipients,
            reply_to=[order.email],
        )
    else:
        logger.warning('No order notification recipient configured for order %s.', order.reference)

    sent_customer = _send(
        f'ThemeHaven order {reference} confirmed',
        'order_confirmation',
        context,
        [order.email],
        reply_to=[_reply_address()],
    )

    order.notification_sent = sent_owner
    order.confirmation_sent = sent_customer
    order.save(update_fields=['notification_sent', 'confirmation_sent', 'updated_at'])
    return {'owner': sent_owner, 'customer': sent_customer}
