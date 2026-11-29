import logging

from django.conf import settings
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm, PasswordResetForm
from django.contrib.auth.views import PasswordResetConfirmView, PasswordResetView
from django.contrib.auth.tokens import default_token_generator
from django.contrib import messages
from django.core.signing import BadSignature, SignatureExpired, dumps, loads
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .auth_forms import ConsentForm, LoginForm, PasswordConfirmationForm, ProfileForm, SignUpForm
from .models import CustomerProfile

logger = logging.getLogger(__name__)

VERIFY_SALT = 'themehaven-email-verification'
UNSUBSCRIBE_SALT = 'themehaven-email-unsubscribe'


class LoggedPasswordResetForm(PasswordResetForm):
    def send_mail(self, subject_template_name, email_template_name, context, from_email, to_email, html_email_template_name=None):
        result = super().send_mail(
            subject_template_name,
            email_template_name,
            context,
            from_email,
            to_email,
            html_email_template_name,
        )
        from growth_center.email_service import record_transactional_send

        record_transactional_send(
            recipient=to_email,
            subject=context.get('subject', 'Password reset'),
            purpose='password_reset',
            status='sent' if result else 'failed',
        )
        return result


def verification_token(user):
    return dumps({'user_id': user.pk, 'email': user.email}, salt=VERIFY_SALT)


def unsubscribe_token(user):
    return dumps({'user_id': user.pk}, salt=UNSUBSCRIBE_SALT)


def send_verification_email(user, request=None):
    from growth_center.email_service import send_transactional_email

    token = verification_token(user)
    path = reverse('account_verify_email', args=[token])
    url = request.build_absolute_uri(path) if request else f'{settings.SITE_BASE_URL or ""}{path}'
    context = {
        'name': user.first_name or user.get_username(),
        'verification_url': url,
        'site_name': 'ThemeHaven',
        'support_url': request.build_absolute_uri(reverse('support')) if request else '/support/',
    }
    return send_transactional_email(
        subject='Verify your ThemeHaven email address',
        template='email/transactional/verify_email.html',
        context=context,
        recipient=user.email,
        purpose='email_verification',
        dedupe_key=f'verify:{user.pk}:{user.email.lower()}',
    )


def signup(request):
    if request.user.is_authenticated:
        return redirect('account_dashboard')
    if request.method == 'POST':
        form = SignUpForm(request.POST, request.FILES)
        if form.is_valid():
            user = form.save()
            login(request, user, backend='core.auth_backends.EmailBackend')
            messages.success(request, f'Welcome to ThemeHaven, {user.first_name}! Your account is ready.')
            send_verification_email(user, request)
            from growth_center.email_service import run_automation

            run_automation('welcome', user=user, request=request)
            return redirect('account_dashboard')
        messages.error(request, 'Please correct the highlighted fields to create your account.')
    else:
        form = SignUpForm()
    return render(request, 'accounts/signup.html', {'form': form})


def login_view(request):
    if request.user.is_authenticated:
        return redirect(request.GET.get('next') or 'account_dashboard')
    if request.method == 'POST':
        form = LoginForm(request.POST)
        if form.is_valid():
            user = authenticate(
                request,
                email=form.cleaned_data['email'],
                password=form.cleaned_data['password'],
            )
            if user is not None:
                login(request, user)
                if form.cleaned_data.get('remember_me'):
                    request.session.set_expiry(settings.SESSION_COOKIE_AGE)
                else:
                    request.session.set_expiry(0)
                messages.success(request, f'Welcome back, {user.first_name or user.get_username()}!')
                next_url = request.POST.get('next') or request.GET.get('next') or 'account_dashboard'
                return redirect(next_url)
            messages.error(request, 'The email or password you entered is incorrect.')
        else:
            messages.error(request, 'Enter a valid email address and password.')
    else:
        form = LoginForm(initial={'email': request.GET.get('email', '')})
    return render(request, 'accounts/login.html', {'form': form, 'next': request.GET.get('next', '')})


@require_POST
def logout_view(request):
    if request.user.is_authenticated:
        logout(request)
        messages.success(request, 'You have been signed out successfully.')
    return redirect('home')


@login_required
def dashboard(request):
    profile = CustomerProfile.objects.select_related('user').get(user=request.user)
    from growth_center.email_models import EmailSend

    emails = EmailSend.objects.filter(email__iexact=request.user.email).order_by('-created_at')[:8]
    context = {
        'profile': profile,
        'email_sends': emails,
        'email_count': EmailSend.objects.filter(email__iexact=request.user.email).count(),
        'unsubscribe_token': unsubscribe_token(request.user),
    }
    return render(request, 'accounts/dashboard.html', context)


@login_required
def profile_settings(request):
    profile = request.user.customer_profile
    if request.method == 'POST':
        previous_email = request.user.email.lower()
        form = ProfileForm(request.POST, request.FILES, instance=request.user)
        if form.is_valid():
            form.save()
            if request.user.email.lower() != previous_email:
                send_verification_email(request.user, request)
            messages.success(request, 'Your profile information has been updated.')
            return redirect('account_profile')
        errors = []
        for field_name, field_errors in form.errors.items():
            errors.append(f'{field_name}: {" ".join(field_errors)}')
        detail = ' '.join(errors)
        messages.error(request, f'Please correct the highlighted profile fields. {detail}'.strip())
    else:
        form = ProfileForm(instance=request.user, initial={'phone': profile.phone})
    return render(request, 'accounts/profile.html', {'form': form, 'profile': profile})


@login_required
def preferences(request):
    profile = request.user.customer_profile
    if request.method == 'POST':
        form = ConsentForm(request.POST)
        if form.is_valid():
            profile.set_marketing_consent(form.cleaned_data['marketing_consent'], source='preferences')
            if form.cleaned_data['marketing_consent']:
                messages.success(request, 'Email updates are enabled. You can unsubscribe at any time.')
            else:
                messages.success(request, 'Email updates are disabled. Account emails will still be delivered.')
            return redirect('account_preferences')
    else:
        form = ConsentForm(initial={'marketing_consent': profile.marketing_consent})
    return render(request, 'accounts/preferences.html', {
        'form': form,
        'profile': profile,
        'unsubscribe_token': unsubscribe_token(request.user),
    })


@login_required
@require_POST
def resend_verification(request):
    profile = request.user.customer_profile
    if profile.is_email_verified:
        messages.info(request, 'Your email address is already verified.')
    elif send_verification_email(request.user, request)[1] == 'sent':
        messages.success(request, 'A verification email has been sent to your inbox.')
    else:
        messages.error(request, 'The verification email could not be sent. Please try again later.')
    return redirect('account_dashboard')


def verify_email(request, token):
    try:
        data = loads(token, salt=VERIFY_SALT, max_age=60 * 60 * 24 * 7)
    except (BadSignature, SignatureExpired):
        messages.error(request, 'This verification link is invalid or has expired.')
        return redirect('account_dashboard' if request.user.is_authenticated else 'home')
    from django.contrib.auth import get_user_model

    user = get_user_model().objects.filter(pk=data.get('user_id'), email__iexact=data.get('email', '')).first()
    if not user:
        messages.error(request, 'This verification link is invalid or has expired.')
        return redirect('account_dashboard' if request.user.is_authenticated else 'home')
    profile = user.customer_profile
    if not profile.email_verified_at:
        profile.email_verified_at = timezone.now()
        profile.save(update_fields=['email_verified_at', 'updated_at'])
    messages.success(request, 'Your email address has been verified.')
    return redirect('account_dashboard' if request.user.is_authenticated else 'account_login')


def unsubscribe(request, token):
    try:
        data = loads(token, salt=UNSUBSCRIBE_SALT)
    except BadSignature:
        return render(request, 'accounts/unsubscribe.html', {'valid': False}, status=400)
    from django.contrib.auth import get_user_model

    user = get_user_model().objects.filter(pk=data.get('user_id')).first()
    if not user:
        return render(request, 'accounts/unsubscribe.html', {'valid': False}, status=400)
    profile = user.customer_profile
    if profile.marketing_consent:
        profile.set_marketing_consent(False, source='unsubscribe_link')
    return render(request, 'accounts/unsubscribe.html', {'valid': True, 'profile': profile})


def nav_state(request):
    user = request.user
    if not user.is_authenticated:
        return JsonResponse({'authenticated': False})
    return JsonResponse({
        'authenticated': True,
        'name': user.first_name or user.get_username(),
        'initials': (user.first_name[:1] or user.get_username()[:1]).upper(),
        'dashboard_url': reverse('account_dashboard'),
        'profile_url': reverse('account_profile'),
        'preferences_url': reverse('account_preferences'),
    })


password_reset = PasswordResetView.as_view(
    template_name='accounts/password_reset.html',
    email_template_name='email/transactional/password_reset_email.html',
    html_email_template_name='email/transactional/password_reset_email.html',
    subject_template_name='email/transactional/password_reset_subject.txt',
    success_url='/accounts/password-reset/done/',
    form_class=LoggedPasswordResetForm,
)

def password_reset_done_view(request):
    from django.contrib.auth.views import PasswordResetDoneView

    return PasswordResetDoneView.as_view(template_name='accounts/password_reset_done.html')(request)


def password_reset_confirm(request, uidb64, token):
    view = PasswordResetConfirmView.as_view(
        template_name='accounts/password_reset_confirm.html',
        success_url='/accounts/password-reset/complete/',
        post_reset_login=False,
        token_generator=default_token_generator,
    )
    return view(request, uidb64=uidb64, token=token)


def password_reset_complete(request):
    from django.contrib.auth.views import PasswordResetCompleteView

    return PasswordResetCompleteView.as_view(template_name='accounts/password_reset_complete.html')(request)


@login_required
def change_password(request):
    if request.method == 'POST':
        form = PasswordChangeForm(request.user, request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)
            messages.success(request, 'Your password has been changed successfully.')
            return redirect('account_dashboard')
        messages.error(request, 'Please correct the highlighted password fields.')
    else:
        form = PasswordChangeForm(request.user)
    return render(request, 'accounts/password_change.html', {'form': form})


@login_required
@require_POST
def confirm_password(request):
    form = PasswordConfirmationForm(request.POST, user=request.user)
    if not form.is_valid():
        messages.error(request, 'Password confirmation failed.')
    else:
        messages.success(request, 'Identity confirmed.')
    return redirect('account_dashboard')
