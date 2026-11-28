from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from growth_center.email_models import (
    AudienceSegment,
    EmailCampaign,
    EmailSend,
    EmailSettings,
    EmailTemplate,
    PlanAnnouncement,
)
from growth_center.email_service import (
    create_campaign_from_announcement,
    send_campaign,
    track_click,
    track_open,
)
from products.models import WordPressTheme


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class EmailMarketingTests(TestCase):
    password = 'Str0ng-Passw0rd!'

    def setUp(self):
        self.admin = get_user_model().objects.create_superuser('mail-admin', 'mail-admin@example.com', self.password)
        self.opted_in = get_user_model().objects.create_user('opted-in', 'opted@example.com', self.password)
        self.opted_in.customer_profile.set_marketing_consent(True, source='signup')
        self.opted_out = get_user_model().objects.create_user('opted-out', 'opted-out@example.com', self.password)
        self.staff = get_user_model().objects.create_user('marketing-staff', 'staff@example.com', self.password, is_staff=True)
        self.staff.customer_profile.set_marketing_consent(True, source='admin')
        self.segment = AudienceSegment.objects.create(name='Opted in', filter_kind='opted_in', created_by=self.admin)
        self.template = EmailTemplate.objects.get(template_key='DEFAULT-PLAN')

    def _campaign(self, **kwargs):
        values = {
            'name': 'Launch update',
            'subject': 'A new theme is here',
            'segment': self.segment,
            'template': self.template,
            'content_html': '<p>Explore the newest theme.</p>',
            'created_by': self.admin,
        }
        values.update(kwargs)
        return EmailCampaign.objects.create(**values)

    def test_segment_only_includes_active_opted_in_non_staff_users(self):
        recipients = list(self.segment.get_recipients())
        self.assertEqual([user.email for user in recipients], ['opted@example.com'])

    def test_campaign_requires_approval_before_sending(self):
        campaign = self._campaign()
        with self.assertRaises(ValidationError):
            send_campaign(campaign)
        self.assertEqual(len(mail.outbox), 0)

    def test_approved_campaign_sends_once_and_records_tracking(self):
        campaign = self._campaign()
        campaign.approved_at = timezone.now()
        campaign.approved_by = self.admin
        campaign.save(update_fields=['approved_at', 'approved_by', 'updated_at'])

        result = send_campaign(campaign)
        self.assertEqual(result['sent'], 1)
        self.assertEqual(len(mail.outbox), 1)
        send = EmailSend.objects.get(campaign=campaign)
        self.assertEqual(send.email, 'opted@example.com')
        self.assertEqual(send.status, 'sent')
        self.assertTrue(send.tracking_key)

        with self.assertRaises(ValidationError):
            send_campaign(campaign)

        track_open(send.tracking_key)
        track_click(send.tracking_key)
        send.refresh_from_db()
        self.assertIsNotNone(send.opened_at)
        self.assertIsNotNone(send.clicked_at)

    def test_manual_audience_supports_tags(self):
        self.opted_in.customer_profile.tags = 'wordpress, vip'
        self.opted_in.customer_profile.save(update_fields=['tags', 'updated_at'])
        segment = AudienceSegment.objects.create(
            name='WordPress VIPs',
            filter_kind='opted_in',
            product_kind='wordpress',
            tags='wordpress, vip',
        )
        self.assertEqual([user.pk for user in segment.get_recipients()], [self.opted_in.pk])

    def test_plan_publish_creates_announcement_and_unapproved_campaign(self):
        product = WordPressTheme.objects.create(
            title='Fresh Business Theme',
            slug='fresh-business-theme',
            short_description='A clean theme for modern businesses.',
            description='Full description.',
            thumbnail='',
            download_file='',
            theme_version='1.0',
            price=Decimal('49.00'),
            is_active=True,
        )
        announcement = PlanAnnouncement.objects.get(source_key=f'wordpress:{product.pk}')
        self.assertEqual(announcement.status, 'ready')
        self.assertIsNotNone(announcement.campaign)
        self.assertIsNone(announcement.campaign.approved_at)
        self.assertEqual(len(mail.outbox), 0)

        campaign = create_campaign_from_announcement(announcement, self.admin)
        self.assertEqual(campaign.pk, announcement.campaign_id)

    def test_email_settings_are_singleton(self):
        config = EmailSettings.load()
        config.brand_name = 'ThemeHaven Studio'
        config.save()
        self.assertEqual(EmailSettings.objects.count(), 1)
        self.assertEqual(EmailSettings.load().brand_name, 'ThemeHaven Studio')

    def test_admin_pages_require_staff_and_render_sections(self):
        urls = [
            reverse('admin:growth-email-dashboard'),
            reverse('admin:growth-email-campaigns'),
            reverse('admin:growth-email-templates'),
            reverse('admin:growth-email-subscribers'),
            reverse('admin:growth-email-segments'),
            reverse('admin:growth-email-automations'),
            reverse('admin:growth-email-announcements'),
            reverse('admin:growth-email-analytics'),
            reverse('admin:growth-email-history'),
            reverse('admin:growth-email-settings'),
            reverse('admin:growth-center-user-data'),
        ]
        self.assertEqual(self.client.get(urls[0]).status_code, 302)
        self.client.force_login(self.admin)
        for url in urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)

        html = self.client.get(reverse('admin:growth-email-dashboard')).content.decode()
        for label in ('Campaigns', 'Email Templates', 'Subscribers', 'Plan Announcements', 'User Data'):
            self.assertIn(label, html)

    def test_admin_approval_and_send_action(self):
        campaign = self._campaign()
        self.client.force_login(self.admin)
        url = reverse('admin:growth-email-campaign-action', args=[campaign.campaign_key])
        response = self.client.post(url, {'action': 'approve'})
        self.assertEqual(response.status_code, 302)
        campaign.refresh_from_db()
        self.assertEqual(campaign.approved_by, self.admin)

        response = self.client.post(url, {'action': 'send'})
        self.assertEqual(response.status_code, 302)
        campaign.refresh_from_db()
        self.assertEqual(campaign.status, 'sent')
        self.assertEqual(len(mail.outbox), 1)

    def test_tracking_endpoints_record_opens_and_clicks(self):
        campaign = self._campaign()
        campaign.approved_at = timezone.now()
        campaign.save(update_fields=['approved_at', 'updated_at'])
        send_campaign(campaign)
        send = EmailSend.objects.get(campaign=campaign)

        response = self.client.get(f'/email/track/open/{send.tracking_key}.gif')
        self.assertEqual(response.status_code, 200)
        response = self.client.get(f'/email/track/click/{send.tracking_key}/', {'next': '/support/'})
        self.assertRedirects(response, '/support/')
        send.refresh_from_db()
        self.assertIsNotNone(send.opened_at)
        self.assertIsNotNone(send.clicked_at)
