import base64

from django.conf import settings
from django.http import HttpResponse, HttpResponseRedirect
from django.utils.http import url_has_allowed_host_and_scheme

from .email_service import track_click as record_click
from .email_service import track_open as record_open

PIXEL = base64.b64decode('R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7')


def open_pixel(request, tracking_key):
    from .email_models import EmailSettings

    if EmailSettings.load().tracking_enabled:
        record_open(tracking_key)
    return HttpResponse(PIXEL, content_type='image/gif')


def click_redirect(request, tracking_key):
    from .email_models import EmailSettings

    if EmailSettings.load().tracking_enabled:
        record_click(tracking_key)
    target = request.GET.get('next', '/')
    if not url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        target = '/'
    return HttpResponseRedirect(target)
