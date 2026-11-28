from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

from .email_models import (
    AudienceSegment,
    EmailAutomation,
    EmailCampaign,
    EmailSettings,
    EmailTemplate,
    PlanAnnouncement,
)


class EmailCampaignForm(forms.ModelForm):
    scheduled_at = forms.DateTimeField(
        required=False,
        widget=forms.DateTimeInput(attrs={'type': 'datetime-local'}),
    )

    class Meta:
        model = EmailCampaign
        fields = [
            'name', 'subject', 'sender_name', 'sender_email', 'reply_to_email',
            'template', 'segment', 'content_html', 'content_text', 'status',
            'scheduled_at', 'notes',
        ]
        widgets = {
            'content_html': forms.Textarea(attrs={'rows': 8}),
            'content_text': forms.Textarea(attrs={'rows': 5}),
            'notes': forms.Textarea(attrs={'rows': 3}),
        }

    def clean(self):
        cleaned = super().clean()
        status = cleaned.get('status')
        if status in {'sending', 'sent'} and not self.instance._state.adding:
            if EmailCampaign.objects.filter(pk=self.instance.pk, status__in={'sending', 'sent'}).exists():
                raise ValidationError('Sent campaigns cannot be edited. Create a new campaign instead.')
        if status == 'scheduled' and not cleaned.get('scheduled_at'):
            raise ValidationError('Choose a date and time for a scheduled campaign.')
        return cleaned


class EmailTemplateForm(forms.ModelForm):
    class Meta:
        model = EmailTemplate
        fields = ['name', 'kind', 'subject', 'html_body', 'text_body', 'is_active']
        widgets = {
            'html_body': forms.Textarea(attrs={'rows': 12}),
            'text_body': forms.Textarea(attrs={'rows': 6}),
        }


class AudienceSegmentForm(forms.ModelForm):
    manual_members = forms.ModelMultipleChoiceField(
        queryset=None,
        required=False,
        widget=forms.SelectMultiple(attrs={'size': 8}),
    )

    class Meta:
        model = AudienceSegment
        fields = [
            'name', 'description', 'filter_kind', 'product_kind', 'tags',
            'days_since_registration', 'manual_members', 'is_active',
        ]
        widgets = {'description': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, **kwargs):
        from django.contrib.auth import get_user_model

        super().__init__(*args, **kwargs)
        self.fields['manual_members'].queryset = get_user_model().objects.filter(is_active=True).order_by('email')


class EmailAutomationForm(forms.ModelForm):
    class Meta:
        model = EmailAutomation
        fields = [
            'name', 'trigger', 'template', 'subject', 'segment',
            'delay_minutes', 'is_active',
        ]


class EmailSettingsForm(forms.ModelForm):
    class Meta:
        model = EmailSettings
        exclude = ['id', 'updated_at']


class PlanAnnouncementForm(forms.ModelForm):
    class Meta:
        model = PlanAnnouncement
        fields = ['source_title', 'source_description', 'source_url', 'price_label', 'status', 'campaign']


class SubscriberActionForm(forms.Form):
    ACTIONS = (
        ('opt_in', 'Opt in to marketing emails'),
        ('opt_out', 'Opt out of marketing emails'),
        ('verify', 'Mark email as verified'),
        ('tag', 'Add tags'),
    )
    action = forms.ChoiceField(choices=ACTIONS)
    tags = forms.CharField(required=False, help_text='Comma-separated tags to add.')

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('action') == 'tag' and not cleaned.get('tags'):
            raise ValidationError('Enter at least one tag.')
        return cleaned


class UserDataFilterForm(forms.Form):
    q = forms.CharField(required=False, label='Search name or email')
    consent = forms.ChoiceField(
        required=False,
        choices=(('', 'Any consent'), ('yes', 'Opted in'), ('no', 'Opted out')),
    )
    verified = forms.ChoiceField(
        required=False,
        choices=(('', 'Any verification'), ('yes', 'Verified'), ('no', 'Unverified')),
    )
    source = forms.ChoiceField(
        required=False,
        choices=(('', 'Any source'), ('signup', 'Sign up'), ('import', 'Import'), ('admin', 'Admin')),
    )
    plan = forms.ChoiceField(
        required=False,
        choices=(('', 'Any plan interest'), ('wordpress', 'WordPress themes'), ('excel', 'Excel dashboards')),
    )
    from_date = forms.DateField(required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    to_date = forms.DateField(required=False, widget=forms.DateInput(attrs={'type': 'date'}))

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get('from_date')
        end = cleaned.get('to_date')
        if start and end and start > end:
            raise ValidationError('The start date must be before the end date.')
        return cleaned


def parse_datetime_local(value):
    if not value:
        return None
    from django.conf import settings

    parsed = timezone.datetime.strptime(value, '%Y-%m-%dT%H:%M')
    return timezone.make_aware(parsed) if settings.USE_TZ else parsed
