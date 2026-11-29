import re
import uuid

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.contrib.auth.password_validation import validate_password

from .models import CustomerProfile
from .validators import validate_avatar_upload

USERNAME_ALLOWED = re.compile(r'[^a-z0-9_.-]+')


def normalize_email(value):
    return (value or '').strip().lower()


def generate_username(email):
    local = email.split('@', 1)[0]
    base = USERNAME_ALLOWED.sub('', local.lower()).strip('._-')[:80] or 'customer'
    candidate = base
    while get_user_model().objects.filter(username__iexact=candidate).exists():
        candidate = f'{base}-{uuid.uuid4().hex[:8]}'
    return candidate


def validate_unique_email(email, exclude_user=None):
    email = normalize_email(email)
    if not email:
        raise forms.ValidationError('Email address is required.')
    queryset = get_user_model().objects.filter(email__iexact=email)
    profile_query = CustomerProfile.objects.filter(email__iexact=email)
    if exclude_user and exclude_user.pk:
        queryset = queryset.exclude(pk=exclude_user.pk)
        profile_query = profile_query.exclude(user_id=exclude_user.pk)
    if queryset.exists() or profile_query.exists():
        raise forms.ValidationError('An account with this email address already exists.')
    return email


class SignUpForm(forms.Form):
    name = forms.CharField(
        label='Full name',
        max_length=150,
        widget=forms.TextInput(attrs={'autocomplete': 'name', 'placeholder': 'Your full name'}),
    )
    email = forms.EmailField(
        label='Email address',
        widget=forms.EmailInput(attrs={'autocomplete': 'email', 'placeholder': 'you@example.com'}),
    )
    avatar = forms.FileField(
        label='Profile photo (optional)',
        required=False,
        validators=[validate_avatar_upload],
        widget=forms.ClearableFileInput(attrs={'accept': 'image/*,.heic,.heif,.avif'}),
    )
    password1 = forms.CharField(
        label='Password',
        widget=forms.PasswordInput(attrs={'autocomplete': 'new-password', 'placeholder': 'Create a password'}),
    )
    password2 = forms.CharField(
        label='Confirm password',
        widget=forms.PasswordInput(attrs={'autocomplete': 'new-password', 'placeholder': 'Repeat your password'}),
    )
    marketing_consent = forms.BooleanField(
        label='Receive updates about new plans, offers, features and announcements via email.',
        required=False,
    )
    website = forms.CharField(required=False, widget=forms.TextInput(attrs={'autocomplete': 'off', 'tabindex': '-1'}))

    def clean_name(self):
        value = ' '.join((self.cleaned_data.get('name') or '').split())
        if len(value) < 2:
            raise forms.ValidationError('Enter your full name.')
        return value

    def clean_email(self):
        return validate_unique_email(self.cleaned_data.get('email'))

    def clean_website(self):
        return (self.cleaned_data.get('website') or '').strip()

    def clean(self):
        cleaned = super().clean()
        password1 = cleaned.get('password1')
        password2 = cleaned.get('password2')
        if cleaned.get('website'):
            self.add_error(None, 'This form could not be submitted. Please try again.')
        if password1 and password2 and password1 != password2:
            self.add_error('password2', 'The passwords do not match.')
        if password1:
            user = get_user_model()(
                username=generate_username(cleaned.get('email', 'customer')),
                email=cleaned.get('email', ''),
                first_name=cleaned.get('name', ''),
            )
            try:
                validate_password(password1, user=user)
            except forms.ValidationError as error:
                self.add_error('password1', error)
        return cleaned

    def save(self):
        user = get_user_model().objects.create_user(
            username=generate_username(self.cleaned_data['email']),
            email=self.cleaned_data['email'],
            password=self.cleaned_data['password1'],
            first_name=self.cleaned_data['name'],
            is_staff=False,
            is_superuser=False,
        )
        profile = CustomerProfile.objects.get(user=user)
        profile.source = 'signup'
        avatar = self.cleaned_data.get('avatar')
        if avatar:
            profile.avatar = avatar
        if self.cleaned_data.get('marketing_consent'):
            profile.set_marketing_consent(True, source='signup')
        else:
            profile.save(update_fields=['source', 'avatar', 'updated_at'] if avatar else ['source', 'updated_at'])
        return user


class LoginForm(forms.Form):
    email = forms.EmailField(
        label='Email address',
        widget=forms.EmailInput(attrs={'autocomplete': 'username', 'placeholder': 'you@example.com'}),
    )
    password = forms.CharField(
        label='Password',
        widget=forms.PasswordInput(attrs={'autocomplete': 'current-password', 'placeholder': 'Your password'}),
    )
    remember_me = forms.BooleanField(label='Keep me signed in', required=False)

    def clean_email(self):
        return normalize_email(self.cleaned_data.get('email'))


class ProfileForm(forms.ModelForm):
    email = forms.EmailField(label='Email address')
    phone = forms.CharField(label='Phone', max_length=40, required=False)
    avatar = forms.FileField(
        label='Profile photo',
        required=False,
        validators=[validate_avatar_upload],
        widget=forms.ClearableFileInput(attrs={'accept': 'image/*,.heic,.heif,.avif'}),
    )
    remove_avatar = forms.BooleanField(label='Remove profile photo', required=False)

    class Meta:
        model = get_user_model()
        fields = ('first_name', 'last_name', 'email')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['first_name'].label = 'First name'
        self.fields['first_name'].required = False
        self.fields['last_name'].label = 'Last name'
        self.fields['phone'].initial = self.instance.customer_profile.phone if self.instance.pk else ''
        self.fields['avatar'].initial = self.instance.customer_profile.avatar if self.instance.pk else ''
        for name, field in self.fields.items():
            autocomplete = {
                'first_name': 'given-name',
                'last_name': 'family-name',
                'email': 'email',
                'phone': 'tel',
            }.get(name)
            if autocomplete:
                field.widget.attrs['autocomplete'] = autocomplete
            else:
                field.widget.attrs.pop('autocomplete', None)

    def clean_email(self):
        return validate_unique_email(self.cleaned_data.get('email'), exclude_user=self.instance)

    def clean_first_name(self):
        value = (self.cleaned_data.get('first_name') or '').strip()
        if value:
            return value
        fallback = (
            getattr(self.instance, 'username', '')
            or getattr(self.instance, 'email', '')
            or 'Customer'
        )
        return fallback.split('@')[0].strip() or 'Customer'

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit:
            profile = user.customer_profile
            profile.phone = self.cleaned_data['phone']
            if self.cleaned_data.get('remove_avatar'):
                avatar = profile.avatar
                profile.avatar = None
                if avatar:
                    avatar.delete(save=False)
            elif self.cleaned_data.get('avatar'):
                profile.avatar = self.cleaned_data['avatar']
            profile.save(update_fields=['phone', 'avatar', 'updated_at'])
        return user


class ConsentForm(forms.Form):
    marketing_consent = forms.BooleanField(
        label='Receive updates about new plans, offers, features and announcements via email.',
        required=False,
    )


class PasswordConfirmationForm(forms.Form):
    password = forms.CharField(label='Current password', widget=forms.PasswordInput(attrs={'autocomplete': 'current-password'}))

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_password(self):
        password = self.cleaned_data.get('password')
        if not self.user or not check_password(password, self.user.password):
            raise forms.ValidationError('Your current password is incorrect.')
        return password
