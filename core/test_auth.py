from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from core.auth_views import unsubscribe_token
from core.models import CustomerProfile


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class FrontendAuthTests(TestCase):
    password = 'Str0ng-Passw0rd!'

    def test_navbar_never_links_regular_users_to_admin_login(self):
        html = self.client.get('/').content.decode()
        self.assertIn(reverse('account_login'), html)
        self.assertIn(reverse('account_signup'), html)
        self.assertNotIn('/admin/login/', html)

    def test_signup_creates_non_staff_user_and_records_emails(self):
        response = self.client.post(reverse('account_signup'), {
            'name': 'Taylor Customer',
            'email': 'Taylor@Example.com',
            'password1': self.password,
            'password2': self.password,
            'marketing_consent': 'on',
        })
        self.assertEqual(response.status_code, 302)
        user = get_user_model().objects.get(email__iexact='taylor@example.com')
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(user.customer_profile.marketing_consent)
        self.assertEqual(user.customer_profile.email, 'taylor@example.com')
        self.assertEqual(user.customer_profile.source, 'signup')
        self.assertEqual(len(mail.outbox), 2)
        self.assertTrue(any('Verify your ThemeHaven email' in message.subject for message in mail.outbox))
        self.assertTrue(any('Welcome to ThemeHaven' in message.subject for message in mail.outbox))

    def test_duplicate_email_is_rejected_case_insensitively(self):
        get_user_model().objects.create_user('existing', 'existing@example.com', self.password)
        response = self.client.post(reverse('account_signup'), {
            'name': 'Another Customer',
            'email': 'EXISTING@example.com',
            'password1': self.password,
            'password2': self.password,
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'An account with this email address already exists.')
        self.assertEqual(get_user_model().objects.count(), 1)

    def test_email_login_and_logout_use_frontend_only(self):
        get_user_model().objects.create_user('customer1', 'customer1@example.com', self.password)
        response = self.client.post(reverse('account_login'), {
            'email': 'CUSTOMER1@example.com',
            'password': self.password,
        })
        self.assertRedirects(response, reverse('account_dashboard'))
        self.assertEqual(int(self.client.session['_auth_user_id']), get_user_model().objects.get(email='customer1@example.com').pk)

        response = self.client.get('/')
        self.assertIn(reverse('account_dashboard'), response.content.decode())
        self.assertNotIn('/admin/login/', response.content.decode())

        response = self.client.get(reverse('account_logout'))
        self.assertEqual(response.status_code, 405)
        self.client.post(reverse('account_logout'))
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_profile_update_resets_verification_and_sends_new_confirmation(self):
        user = get_user_model().objects.create_user('profileuser', 'old@example.com', self.password)
        user.customer_profile.email_verified_at = '2026-01-01T00:00:00Z'
        user.customer_profile.save(update_fields=['email_verified_at', 'updated_at'])
        self.client.force_login(user)

        response = self.client.post(reverse('account_profile'), {
            'first_name': 'New',
            'last_name': 'Name',
            'email': 'new@example.com',
            'phone': '+1 555 0100',
        })
        self.assertEqual(response.status_code, 302)
        user.refresh_from_db()
        self.assertEqual(user.email, 'new@example.com')
        self.assertEqual(user.customer_profile.phone, '+1 555 0100')
        self.assertIsNone(user.customer_profile.email_verified_at)
        self.assertTrue(mail.outbox)

    def test_preferences_and_unsubscribe_link_respect_consent(self):
        user = get_user_model().objects.create_user('consentuser', 'consent@example.com', self.password)
        user.customer_profile.set_marketing_consent(True, source='signup')
        self.client.force_login(user)

        response = self.client.post(reverse('account_preferences'), {})
        self.assertEqual(response.status_code, 302)
        user.customer_profile.refresh_from_db()
        self.assertFalse(user.customer_profile.marketing_consent)

        user.customer_profile.set_marketing_consent(True, source='signup')
        url = reverse('account_unsubscribe', args=[unsubscribe_token(user)])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        user.customer_profile.refresh_from_db()
        self.assertFalse(user.customer_profile.marketing_consent)
        self.assertIsNotNone(user.customer_profile.unsubscribed_at)

    def test_dashboard_requires_frontend_login(self):
        response = self.client.get(reverse('account_dashboard'))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('account_login'), response.url)


class CustomerProfileSignalTests(TestCase):
    def test_profile_is_created_for_every_user_with_normalized_email(self):
        user = get_user_model().objects.create_user('signaluser', 'Signal@Example.com', 'Str0ng-Passw0rd!')
        profile = CustomerProfile.objects.get(user=user)
        self.assertEqual(profile.email, 'signal@example.com')
        self.assertFalse(profile.marketing_consent)
        self.assertEqual(profile.source, 'signup')

        user.email = 'Changed@Example.com'
        user.save()
        profile.refresh_from_db()
        self.assertEqual(profile.email, 'changed@example.com')
