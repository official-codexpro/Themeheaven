import html
import re
import uuid
from html.parser import HTMLParser

from django.conf import settings
from django.db import models
from django.template import Context, Template
from django.utils import timezone
from django.utils.text import slugify


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def plain_text_from_html(value):
    parser = _TextExtractor()
    try:
        parser.feed(value or '')
    except Exception:
        return re.sub(r'<[^>]+>', '', value or '')
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(part.strip() for part in parser.parts if part.strip())).strip()


class EmailTemplate(models.Model):
    KIND_CHOICES = (
        ('welcome', 'Welcome Email'),
        ('plan', 'New Plan Announcement'),
        ('product', 'Product Announcement'),
        ('promotional', 'Promotional'),
        ('newsletter', 'Newsletter'),
        ('transactional', 'Transactional'),
        ('custom', 'Custom'),
    )

    template_key = models.CharField(max_length=32, unique=True, editable=False, db_index=True)
    name = models.CharField(max_length=150)
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default='custom', db_index=True)
    subject = models.CharField(max_length=220, blank=True)
    html_body = models.TextField()
    text_body = models.TextField(blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='email_templates')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('name',)
        indexes = [models.Index(fields=['kind', 'is_active'])]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.template_key:
            self.template_key = f'EMT-{uuid.uuid4().hex[:10].upper()}'
        super().save(*args, **kwargs)

    def render_html(self, context):
        return Template(self.html_body or '').render(Context(context))

    def render_text(self, context):
        if self.text_body:
            return Template(self.text_body).render(Context(context))
        return plain_text_from_html(self.render_html(context))


class AudienceSegment(models.Model):
    FILTER_CHOICES = (
        ('opted_in', 'All opted-in subscribers'),
        ('new_users', 'Newly registered users'),
        ('existing_customers', 'Existing customers'),
        ('product_interest', 'Users interested in a product type'),
        ('manual', 'Manually selected members'),
    )
    PRODUCT_CHOICES = (
        ('any', 'Any product type'),
        ('wordpress', 'WordPress themes'),
        ('excel', 'Excel dashboards'),
    )

    segment_key = models.CharField(max_length=32, unique=True, editable=False, db_index=True)
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    filter_kind = models.CharField(max_length=24, choices=FILTER_CHOICES, default='opted_in', db_index=True)
    product_kind = models.CharField(max_length=16, choices=PRODUCT_CHOICES, default='any')
    tags = models.CharField(max_length=300, blank=True, help_text='Comma-separated tags; all tags must match.')
    days_since_registration = models.PositiveIntegerField(null=True, blank=True)
    manual_members = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name='manual_email_segments')
    is_active = models.BooleanField(default=True, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='email_segments')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('name',)

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.segment_key:
            self.segment_key = f'SEG-{uuid.uuid4().hex[:10].upper()}'
        super().save(*args, **kwargs)

    @property
    def tag_list(self):
        return [tag.strip().lower() for tag in (self.tags or '').split(',') if tag.strip()]

    def get_recipients(self):
        from django.contrib.auth import get_user_model
        from core.models import CustomerProfile

        queryset = get_user_model().objects.filter(
            is_active=True,
            customer_profile__marketing_consent=True,
            customer_profile__unsubscribed_at__isnull=True,
        ).exclude(email='').exclude(is_staff=True).select_related('customer_profile').distinct()

        if self.filter_kind == 'manual':
            queryset = queryset.filter(pk__in=self.manual_members.values_list('pk', flat=True))
        elif self.filter_kind == 'new_users':
            days = self.days_since_registration or 30
            queryset = queryset.filter(date_joined__gte=timezone.now() - timezone.timedelta(days=days))
        elif self.filter_kind == 'existing_customers':
            queryset = queryset.filter(date_joined__lt=timezone.now() - timezone.timedelta(days=30))
        elif self.filter_kind == 'product_interest':
            if self.product_kind == 'wordpress':
                queryset = queryset.filter(customer_profile__tags__icontains='wordpress')
            elif self.product_kind == 'excel':
                queryset = queryset.filter(customer_profile__tags__icontains='excel')

        for tag in self.tag_list:
            queryset = queryset.filter(customer_profile__tags__icontains=tag)
        return queryset

    @property
    def recipient_count(self):
        return self.get_recipients().count()


class EmailCampaign(models.Model):
    STATUS_CHOICES = (
        ('draft', 'Draft'),
        ('scheduled', 'Scheduled'),
        ('sending', 'Sending'),
        ('sent', 'Sent'),
        ('failed', 'Failed'),
        ('cancelled', 'Cancelled'),
    )

    campaign_key = models.CharField(max_length=32, unique=True, editable=False, db_index=True)
    name = models.CharField(max_length=180)
    subject = models.CharField(max_length=220)
    sender_name = models.CharField(max_length=120, blank=True)
    sender_email = models.EmailField(blank=True)
    reply_to_email = models.EmailField(blank=True)
    template = models.ForeignKey(EmailTemplate, null=True, blank=True, on_delete=models.SET_NULL, related_name='campaigns')
    segment = models.ForeignKey(AudienceSegment, null=True, blank=True, on_delete=models.SET_NULL, related_name='campaigns')
    content_html = models.TextField(blank=True)
    content_text = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default='draft', db_index=True)
    scheduled_at = models.DateTimeField(null=True, blank=True, db_index=True)
    sent_at = models.DateTimeField(null=True, blank=True, db_index=True)
    approved_at = models.DateTimeField(null=True, blank=True, db_index=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='approved_email_campaigns')
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='email_campaigns')
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-created_at',)
        indexes = [
            models.Index(fields=['status', '-created_at']),
            models.Index(fields=['status', 'scheduled_at']),
        ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.campaign_key:
            self.campaign_key = f'EML-{uuid.uuid4().hex[:10].upper()}'
        super().save(*args, **kwargs)

    @property
    def sent_count(self):
        return self.sends.filter(status='sent').count()

    @property
    def failed_count(self):
        return self.sends.filter(status='failed').count()

    @property
    def recipient_count(self):
        return self.segment.get_recipients().count() if self.segment else 0

    @property
    def open_count(self):
        return self.sends.filter(opened_at__isnull=False).count()

    @property
    def click_count(self):
        return self.sends.filter(clicked_at__isnull=False).count()


class EmailSend(models.Model):
    STATUS_CHOICES = (
        ('queued', 'Queued'),
        ('sent', 'Sent'),
        ('failed', 'Failed'),
        ('skipped', 'Skipped'),
    )
    PURPOSE_CHOICES = (
        ('marketing', 'Marketing Campaign'),
        ('transactional', 'Transactional'),
        ('password_reset', 'Password Reset'),
        ('email_verification', 'Email Verification'),
        ('test', 'Test Email'),
    )

    campaign = models.ForeignKey(EmailCampaign, null=True, blank=True, on_delete=models.SET_NULL, related_name='sends')
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='email_sends')
    email = models.EmailField(db_index=True)
    subject = models.CharField(max_length=220)
    purpose = models.CharField(max_length=32, choices=PURPOSE_CHOICES, default='marketing', db_index=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='queued', db_index=True)
    failure_reason = models.TextField(blank=True)
    message_id = models.CharField(max_length=200, blank=True)
    dedupe_key = models.CharField(max_length=200, unique=True)
    tracking_key = models.CharField(max_length=64, unique=True, db_index=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    opened_at = models.DateTimeField(null=True, blank=True)
    clicked_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ('-created_at',)
        indexes = [
            models.Index(fields=['campaign', 'status']),
            models.Index(fields=['purpose', '-created_at']),
            models.Index(fields=['status', '-created_at']),
        ]

    def __str__(self):
        return f'{self.email}: {self.subject} ({self.status})'


class EmailAutomation(models.Model):
    TRIGGER_CHOICES = (
        ('welcome', 'Welcome email after registration'),
        ('account', 'Account-related email'),
        ('plan_published', 'New plan published'),
        ('product_published', 'New product published'),
        ('special_offer', 'Special offer'),
        ('follow_up', 'Follow-up email'),
    )

    automation_key = models.CharField(max_length=32, unique=True, editable=False, db_index=True)
    name = models.CharField(max_length=150)
    trigger = models.CharField(max_length=24, choices=TRIGGER_CHOICES, db_index=True)
    template = models.ForeignKey(EmailTemplate, null=True, blank=True, on_delete=models.SET_NULL, related_name='automations')
    subject = models.CharField(max_length=220, blank=True)
    segment = models.ForeignKey(AudienceSegment, null=True, blank=True, on_delete=models.SET_NULL, related_name='automations')
    delay_minutes = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=False, db_index=True)
    last_run_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='email_automations')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('name',)
        indexes = [models.Index(fields=['trigger', 'is_active'])]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.automation_key:
            self.automation_key = f'AUT-{uuid.uuid4().hex[:10].upper()}'
        super().save(*args, **kwargs)


class PlanAnnouncement(models.Model):
    STATUS_CHOICES = (
        ('draft', 'Draft'),
        ('ready', 'Ready for review'),
        ('scheduled', 'Scheduled'),
        ('sent', 'Sent'),
        ('archived', 'Archived'),
    )
    PRODUCT_KINDS = (
        ('wordpress', 'WordPress Theme'),
        ('excel', 'Excel Dashboard'),
    )

    announcement_key = models.CharField(max_length=32, unique=True, editable=False, db_index=True)
    source_key = models.CharField(max_length=80, unique=True, db_index=True)
    source_kind = models.CharField(max_length=16, choices=PRODUCT_KINDS)
    source_id = models.PositiveIntegerField()
    source_slug = models.CharField(max_length=180, blank=True)
    source_title = models.CharField(max_length=180)
    source_description = models.TextField(blank=True)
    source_url = models.CharField(max_length=500, blank=True)
    price_label = models.CharField(max_length=60, blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default='draft', db_index=True)
    campaign = models.ForeignKey(EmailCampaign, null=True, blank=True, on_delete=models.SET_NULL, related_name='announcements')
    published_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='plan_announcements')
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-created_at',)
        indexes = [models.Index(fields=['status', '-created_at'])]

    def __str__(self):
        return f'Announcement: {self.source_title}'

    def save(self, *args, **kwargs):
        if not self.announcement_key:
            self.announcement_key = f'PAN-{uuid.uuid4().hex[:10].upper()}'
        if not self.source_key:
            self.source_key = f'{self.source_kind}:{self.source_id}'
        super().save(*args, **kwargs)

    def context(self):
        return {
            'name': 'there',
            'heading': self.source_title,
            'item_title': self.source_title,
            'description': self.source_description,
            'price': self.price_label,
            'cta_label': 'View details',
            'cta_url': self.source_url,
            'product_kind': self.get_source_kind_display(),
        }


class EmailSettings(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    sender_name = models.CharField(max_length=120, default='ThemeHaven')
    sender_email = models.EmailField(blank=True)
    reply_to_email = models.EmailField(blank=True)
    brand_name = models.CharField(max_length=120, default='ThemeHaven')
    logo_url = models.CharField(max_length=500, blank=True)
    footer_text = models.CharField(max_length=400, default='Premium website themes and templates for modern websites.')
    unsubscribe_text = models.CharField(max_length=200, default='You are receiving this email because you opted in to ThemeHaven updates.')
    default_template = models.ForeignKey(EmailTemplate, null=True, blank=True, on_delete=models.SET_NULL, related_name='default_for_settings')
    tracking_enabled = models.BooleanField(default=True)
    max_batch_size = models.PositiveIntegerField(default=200)
    retry_attempts = models.PositiveIntegerField(default=2)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Email Settings'
        verbose_name_plural = 'Email Settings'

    def __str__(self):
        return 'Email Settings'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, _created = cls.objects.get_or_create(pk=1)
        return obj


def build_default_template_body(kind):
    heading = {
        'welcome': 'Welcome to ThemeHaven',
        'plan': 'A new plan is live',
        'product': 'A new product is here',
        'promotional': 'Something special for you',
        'newsletter': 'The latest from ThemeHaven',
        'transactional': 'Your account update',
        'custom': 'Your update from ThemeHaven',
    }.get(kind, 'Your update from ThemeHaven')
    return (
        f'<h1>{heading}</h1>\n'
        '<p>Hello {{ name }},</p>\n'
        '<p>{{ content_html }}</p>\n'
        '<p><a href="{{ cta_url }}">{{ cta_label|default:"Explore now" }}</a></p>\n'
        '<p>Thanks for being part of ThemeHaven.</p>'
    )


DEFAULT_TEMPLATES = (
    ('welcome', 'Welcome Email'),
    ('plan', 'New Plan Announcement'),
    ('product', 'Product Announcement'),
    ('promotional', 'Promotional Update'),
    ('newsletter', 'Newsletter'),
    ('transactional', 'Transactional Notice'),
    ('custom', 'Custom Template'),
)


def slugify_template(kind):
    return slugify(kind)
