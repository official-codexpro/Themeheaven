import hashlib
import math
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.shortcuts import render
from django.utils import timezone

from .models import SecurityThrottle


def client_ip(request):
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if forwarded and getattr(settings, 'SECURE_PROXY_SSL_HEADER', None):
        candidate = forwarded.split(',')[0].strip()
        if candidate:
            return candidate[:64]
    return (request.META.get('REMOTE_ADDR') or 'unknown')[:64]


def throttle_key(action, request, identity=''):
    raw = f'{action}|{client_ip(request)}|{(identity or "").strip().lower()}'
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def _window_start(now, window_minutes):
    return now - timedelta(minutes=window_minutes)


def check_throttle(key, limit=3, window_minutes=15):
    row = SecurityThrottle.objects.filter(key=key).first()
    if row is None:
        return {'blocked': False, 'remaining': limit, 'retry_after': 0}

    now = timezone.now()
    if row.blocked_until and row.blocked_until > now:
        retry = int(math.ceil((row.blocked_until - now).total_seconds()))
        return {'blocked': True, 'remaining': 0, 'retry_after': retry}

    if row.first_seen <= _window_start(now, window_minutes):
        return {'blocked': False, 'remaining': limit, 'retry_after': 0}

    return {
        'blocked': False,
        'remaining': max(0, limit - row.failures),
        'retry_after': 0,
    }


def check_throttles(keys, limit=3, window_minutes=15):
    for key in keys:
        state = check_throttle(key, limit=limit, window_minutes=window_minutes)
        if state['blocked']:
            return state
    return {'blocked': False, 'remaining': limit, 'retry_after': 0}


@transaction.atomic
def register_failure(key, limit=3, window_minutes=15, lockout_minutes=15):
    now = timezone.now()
    queryset = SecurityThrottle.objects.select_for_update()
    row, created = queryset.get_or_create(
        key=key,
        defaults={
            'failures': 0,
            'first_seen': now,
            'last_seen': now,
            'blocked_until': None,
        },
    )
    if created:
        row.first_seen = now

    if row.blocked_until and row.blocked_until > now:
        retry = int(math.ceil((row.blocked_until - now).total_seconds()))
        return {'blocked': True, 'remaining': 0, 'retry_after': retry}

    if row.first_seen <= _window_start(now, window_minutes):
        row.failures = 0
        row.first_seen = now
        row.blocked_until = None

    row.failures += 1
    row.last_seen = now
    blocked = row.failures >= limit
    if blocked:
        row.failures = limit
        row.blocked_until = now + timedelta(minutes=lockout_minutes)

    row.save(update_fields=['failures', 'first_seen', 'last_seen', 'blocked_until'])
    retry = int(math.ceil((row.blocked_until - now).total_seconds())) if blocked else 0
    return {'blocked': blocked, 'remaining': 0 if blocked else limit - row.failures, 'retry_after': retry}


def register_failures(keys, limit=3, window_minutes=15, lockout_minutes=15):
    result = {'blocked': False, 'remaining': limit, 'retry_after': 0}
    for key in keys:
        result = register_failure(
            key,
            limit=limit,
            window_minutes=window_minutes,
            lockout_minutes=lockout_minutes,
        )
        if result['blocked']:
            break
    return result


def clear_throttles(keys):
    if keys:
        SecurityThrottle.objects.filter(key__in=keys).delete()


class AdminLoginThrottleMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.rstrip('/') != '/admin/login' or request.method != 'POST':
            return self.get_response(request)

        username = (request.POST.get('username') or '').strip()
        keys = [
            throttle_key('admin-login-ip', request),
            throttle_key('admin-login-user', request, username),
        ]
        blocked = check_throttles(keys, limit=3, window_minutes=15)
        if blocked['blocked']:
            minutes = max(1, math.ceil(blocked['retry_after'] / 60))
            messages.error(request, f'Too many admin sign-in attempts. Try again in {minutes} minute(s).')
            context = admin_site_context(request, username)
            return render(request, 'admin/login.html', context, status=429)

        response = self.get_response(request)
        if getattr(request, 'user', None) and request.user.is_authenticated:
            clear_throttles(keys)
        else:
            register_failures(keys, limit=3, window_minutes=15, lockout_minutes=15)
        return response


def admin_site_context(request, username=''):
    from django.contrib import admin

    context = admin.site.each_context(request)
    context.update({
        'app_path': request.path,
        'next': request.POST.get('next', ''),
        'username': username,
    })
    return context
