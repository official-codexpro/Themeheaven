import uuid
from collections import defaultdict
from datetime import timedelta

from django.conf import settings as django_settings
from django.contrib import admin, messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .email_forms import (
    AudienceSegmentForm,
    EmailAutomationForm,
    EmailCampaignForm,
    EmailSettingsForm,
    EmailTemplateForm,
    PlanAnnouncementForm,
    SubscriberActionForm,
    UserDataFilterForm,
    parse_datetime_local,
)
from .email_models import (
    AudienceSegment,
    EmailAutomation,
    EmailCampaign,
    EmailSend,
    EmailSettings,
    EmailTemplate,
    PlanAnnouncement,
)
from .email_service import (
    create_campaign_from_announcement,
    run_automation,
    send_campaign,
    send_test_email,
    site_url,
)


SECTION_BY_URL = {
    'growth-email-dashboard': 'dashboard',
    'growth-email-campaigns': 'campaigns',
    'growth-email-campaign-create': 'campaigns',
    'growth-email-campaign-edit': 'campaigns',
    'growth-email-campaign-detail': 'campaigns',
    'growth-email-campaign-action': 'campaigns',
    'growth-email-templates': 'templates',
    'growth-email-template-create': 'templates',
    'growth-email-template-edit': 'templates',
    'growth-email-template-action': 'templates',
    'growth-email-subscribers': 'subscribers',
    'growth-email-subscriber-action': 'subscribers',
    'growth-email-segments': 'segments',
    'growth-email-segment-create': 'segments',
    'growth-email-segment-edit': 'segments',
    'growth-email-segment-action': 'segments',
    'growth-email-automations': 'automations',
    'growth-email-automation-create': 'automations',
    'growth-email-automation-edit': 'automations',
    'growth-email-automation-action': 'automations',
    'growth-email-announcements': 'announcements',
    'growth-email-announcement-edit': 'announcements',
    'growth-email-announcement-action': 'announcements',
    'growth-email-analytics': 'analytics',
    'growth-email-history': 'history',
    'growth-email-send-retry': 'history',
    'growth-email-settings': 'settings',
    'growth-center-user-data': 'user-data',
    'growth-user-data-detail': 'user-data',
    'growth-user-data-action': 'user-data',
}


def _context(request, title, **extra):
    url_name = request.resolver_match.url_name if request.resolver_match else ''
    section = extra.pop('section', SECTION_BY_URL.get(url_name, ''))
    return {**admin.site.each_context(request), 'title': title, 'section': section, **extra}


def _page(request, queryset, per_page=25):
    paginator = Paginator(queryset, per_page)
    return paginator.get_page(request.GET.get('page'))


def _smtp_status():
    backend = django_settings.EMAIL_BACKEND
    return {
        'backend': backend,
        'console': 'console' in backend.lower() or 'locmem' in backend.lower(),
        'host': getattr(django_settings, 'EMAIL_HOST', ''),
        'port': getattr(django_settings, 'EMAIL_PORT', None),
        'user_configured': bool(getattr(django_settings, 'EMAIL_HOST_USER', '')),
        'password_configured': bool(getattr(django_settings, 'EMAIL_HOST_PASSWORD', '')),
        'from_email': django_settings.DEFAULT_FROM_EMAIL,
        'site_url': getattr(django_settings, 'SITE_BASE_URL', ''),
    }


def _campaign_approve(campaign, request):
    if campaign.approved_at:
        return False
    campaign.approved_at = timezone.now()
    campaign.approved_by = request.user
    campaign.save(update_fields=['approved_at', 'approved_by', 'updated_at'])
    return True


@staff_member_required
def email_dashboard(request):
    config = EmailSettings.load()
    total_sent = EmailSend.objects.filter(status='sent').count()
    marketing_sent = EmailSend.objects.filter(status='sent', purpose='marketing').count()
    failed = EmailSend.objects.filter(status='failed').count()
    opens = EmailSend.objects.filter(opened_at__isnull=False).count()
    clicks = EmailSend.objects.filter(clicked_at__isnull=False).count()
    due = EmailCampaign.objects.filter(status='scheduled', scheduled_at__lte=timezone.now()).count()
    pending = EmailCampaign.objects.filter(approved_at__isnull=True, status__in={'draft', 'scheduled'}).count()
    recent = EmailSend.objects.select_related('campaign', 'recipient').order_by('-created_at')[:8]
    campaigns = EmailCampaign.objects.order_by('-created_at')[:6]
    context = _context(
        request,
        'Email Marketing',
        config=config,
        smtp=_smtp_status(),
        total_sent=total_sent,
        marketing_sent=marketing_sent,
        failed=failed,
        opens=opens,
        clicks=clicks,
        open_rate=round((opens / marketing_sent * 100), 1) if marketing_sent else 0,
        click_rate=round((clicks / marketing_sent * 100), 1) if marketing_sent else 0,
        due_count=due,
        pending_count=pending,
        recent_sends=recent,
        campaigns=campaigns,
        subscriber_count=get_user_model().objects.filter(
            customer_profile__marketing_consent=True,
            customer_profile__unsubscribed_at__isnull=True,
        ).count(),
    )
    return render(request, 'admin/growth_center/email/dashboard.html', context)


@staff_member_required
def email_campaigns(request):
    queryset = EmailCampaign.objects.select_related('template', 'segment', 'approved_by').order_by('-created_at')
    status = request.GET.get('status', '')
    search = request.GET.get('q', '')
    if status:
        queryset = queryset.filter(status=status)
    if search:
        queryset = queryset.filter(Q(name__icontains=search) | Q(subject__icontains=search))
    context = _context(
        request,
        'Email Campaigns',
        campaigns=_page(request, queryset),
        status_filter=status,
        search=search,
        status_choices=EmailCampaign.STATUS_CHOICES,
    )
    return render(request, 'admin/growth_center/email/campaigns.html', context)


@staff_member_required
def email_campaign_editor(request, campaign_key=None):
    campaign = get_object_or_404(EmailCampaign, campaign_key=campaign_key) if campaign_key else None
    if campaign and campaign.status in {'sending', 'sent'}:
        messages.error(request, 'Sent campaigns cannot be edited.')
        return redirect('admin:growth-email-campaign-detail', campaign_key=campaign.campaign_key)
    config = EmailSettings.load()
    initial = {}
    if not campaign:
        initial = {'sender_name': config.sender_name, 'sender_email': config.sender_email, 'reply_to_email': config.reply_to_email}
    if request.method == 'POST':
        form = EmailCampaignForm(request.POST, instance=campaign, initial=initial)
        if form.is_valid():
            saved = form.save(commit=False)
            if not saved.pk:
                saved.created_by = request.user
            saved.save()
            form.save_m2m()
            messages.success(request, f'Campaign "{saved.name}" saved.')
            return redirect('admin:growth-email-campaign-detail', campaign_key=saved.campaign_key)
        messages.error(request, 'Correct the highlighted campaign fields.')
    else:
        form = EmailCampaignForm(instance=campaign, initial=initial)
    context = _context(request, 'Edit Email Campaign' if campaign else 'New Email Campaign', form=form, campaign=campaign)
    return render(request, 'admin/growth_center/email/campaign_editor.html', context)


@staff_member_required
def email_campaign_detail(request, campaign_key):
    campaign = get_object_or_404(
        EmailCampaign.objects.select_related('template', 'segment', 'approved_by'),
        campaign_key=campaign_key,
    )
    sends = EmailSend.objects.filter(campaign=campaign).select_related('recipient').order_by('-created_at')
    context = _context(
        request,
        campaign.name,
        campaign=campaign,
        sends=_page(request, sends),
        sent_count=sends.filter(status='sent').count(),
        failed_count=sends.filter(status='failed').count(),
        open_count=sends.filter(opened_at__isnull=False).count(),
        click_count=sends.filter(clicked_at__isnull=False).count(),
    )
    return render(request, 'admin/growth_center/email/campaign_detail.html', context)


@staff_member_required
@require_POST
def email_campaign_action(request, campaign_key):
    campaign = get_object_or_404(EmailCampaign, campaign_key=campaign_key)
    action = request.POST.get('action', '')
    try:
        if action == 'approve':
            messages.success(request, 'Campaign approved and ready to send.' if _campaign_approve(campaign, request) else 'Campaign was already approved.')
        elif action == 'send':
            result = send_campaign(campaign, request=request)
            messages.success(request, f'Campaign sent: {result["sent"]} delivered, {result["failed"]} failed.')
        elif action == 'test':
            _record, result = send_test_email(campaign, request.user, request)
            messages.success(request, 'Test email sent.' if result == 'sent' else 'Test email was not delivered.')
        elif action == 'schedule':
            scheduled = parse_datetime_local(request.POST.get('scheduled_at', ''))
            if not scheduled:
                raise ValueError('Choose a valid date and time.')
            _campaign_approve(campaign, request)
            campaign.scheduled_at = scheduled
            campaign.status = 'scheduled'
            campaign.save(update_fields=['scheduled_at', 'status', 'updated_at'])
            messages.success(request, 'Campaign scheduled.')
        elif action == 'cancel':
            campaign.status = 'cancelled'
            campaign.save(update_fields=['status', 'updated_at'])
            messages.success(request, 'Campaign cancelled.')
        elif action == 'duplicate':
            campaign.pk = None
            campaign.campaign_key = ''
            campaign.name = f'{campaign.name} (copy)'
            campaign.status = 'draft'
            campaign.scheduled_at = None
            campaign.sent_at = None
            campaign.approved_at = None
            campaign.approved_by = None
            campaign.created_by = request.user
            campaign.save()
            messages.success(request, 'Campaign duplicated as a draft.')
            return redirect('admin:growth-email-campaign-detail', campaign_key=campaign.campaign_key)
        elif action == 'delete':
            if campaign.status in {'sending', 'sent'}:
                raise ValueError('Sent campaigns cannot be deleted.')
            campaign.delete()
            messages.success(request, 'Campaign deleted.')
            return redirect('admin:growth-email-campaigns')
        else:
            raise ValueError('Unknown campaign action.')
    except Exception as error:
        messages.error(request, str(error))
    return redirect('admin:growth-email-campaign-detail', campaign_key=campaign.campaign_key)


@staff_member_required
def email_templates(request):
    queryset = EmailTemplate.objects.select_related('created_by').order_by('-updated_at')
    kind = request.GET.get('kind', '')
    if kind:
        queryset = queryset.filter(kind=kind)
    context = _context(
        request,
        'Email Templates',
        templates=_page(request, queryset),
        kind_filter=kind,
        kind_choices=EmailTemplate.KIND_CHOICES,
    )
    return render(request, 'admin/growth_center/email/templates.html', context)


@staff_member_required
def email_template_editor(request, template_key=None):
    template = get_object_or_404(EmailTemplate, template_key=template_key) if template_key else None
    if request.method == 'POST':
        form = EmailTemplateForm(request.POST, instance=template)
        if form.is_valid():
            saved = form.save(commit=False)
            if not saved.pk:
                saved.created_by = request.user
            saved.save()
            messages.success(request, f'Template "{saved.name}" saved.')
            return redirect('admin:growth-email-templates')
        messages.error(request, 'Correct the highlighted template fields.')
    else:
        form = EmailTemplateForm(instance=template)
    return render(request, 'admin/growth_center/email/template_editor.html', _context(request, 'Edit Email Template' if template else 'New Email Template', form=form, template=template))


@staff_member_required
@require_POST
def email_template_action(request, template_key):
    template = get_object_or_404(EmailTemplate, template_key=template_key)
    action = request.POST.get('action', '')
    if action == 'activate':
        template.is_active = True
        template.save(update_fields=['is_active', 'updated_at'])
        messages.success(request, 'Template activated.')
    elif action == 'deactivate':
        template.is_active = False
        template.save(update_fields=['is_active', 'updated_at'])
        messages.success(request, 'Template deactivated.')
    elif action == 'duplicate':
        template.pk = None
        template.template_key = ''
        template.name = f'{template.name} (copy)'
        template.created_by = request.user
        template.save()
        messages.success(request, 'Template duplicated.')
    elif action == 'delete':
        if EmailCampaign.objects.filter(template=template).exists() or EmailAutomation.objects.filter(template=template).exists():
            messages.error(request, 'This template is in use and cannot be deleted.')
        else:
            template.delete()
            messages.success(request, 'Template deleted.')
    else:
        messages.error(request, 'Unknown template action.')
    return redirect('admin:growth-email-templates')


@staff_member_required
def email_subscribers(request):
    profiles = _subscribers_queryset(request)
    context = _context(
        request,
        'Email Subscribers',
        profiles=_page(request, profiles),
        search=request.GET.get('q', ''),
        consent=request.GET.get('consent', ''),
        total=profiles.count(),
        action_form=SubscriberActionForm(),
    )
    return render(request, 'admin/growth_center/email/subscribers.html', context)


def _subscribers_queryset(request):
    from core.models import CustomerProfile

    queryset = CustomerProfile.objects.select_related('user').order_by('-updated_at')
    search = request.GET.get('q', '')
    consent = request.GET.get('consent', '')
    if search:
        queryset = queryset.filter(Q(user__email__icontains=search) | Q(user__first_name__icontains=search) | Q(user__last_name__icontains=search))
    if consent == 'yes':
        queryset = queryset.filter(marketing_consent=True, unsubscribed_at__isnull=True)
    elif consent == 'no':
        queryset = queryset.filter(Q(marketing_consent=False) | Q(unsubscribed_at__isnull=False))
    return queryset


@staff_member_required
@require_POST
def email_subscriber_action(request, user_id):
    user = get_object_or_404(get_user_model(), pk=user_id)
    profile = user.customer_profile
    form = SubscriberActionForm(request.POST)
    if not form.is_valid():
        messages.error(request, 'Invalid subscriber action.')
    else:
        action = form.cleaned_data['action']
        if action == 'opt_in':
            profile.set_marketing_consent(True, source='admin')
            messages.success(request, f'{user.email} opted in to marketing emails.')
        elif action == 'opt_out':
            profile.set_marketing_consent(False, source='admin')
            messages.success(request, f'{user.email} opted out of marketing emails.')
        elif action == 'verify':
            profile.email_verified_at = profile.email_verified_at or timezone.now()
            profile.save(update_fields=['email_verified_at', 'updated_at'])
            messages.success(request, f'{user.email} marked as verified.')
        elif action == 'tag':
            existing = profile.tag_list
            for tag in form.cleaned_data['tags'].split(','):
                value = tag.strip().lower()
                if value and value not in existing:
                    existing.append(value)
            profile.tags = ', '.join(existing)
            profile.save(update_fields=['tags', 'updated_at'])
            messages.success(request, f'Tags updated for {user.email}.')
    return redirect('admin:growth-email-subscribers')


@staff_member_required
def email_segments(request):
    queryset = AudienceSegment.objects.select_related('created_by').order_by('-updated_at')
    context = _context(request, 'Audience Segments', segments=_page(request, queryset))
    return render(request, 'admin/growth_center/email/segments.html', context)


@staff_member_required
def email_segment_editor(request, segment_key=None):
    segment = get_object_or_404(AudienceSegment, segment_key=segment_key) if segment_key else None
    if request.method == 'POST':
        form = AudienceSegmentForm(request.POST, instance=segment)
        if form.is_valid():
            saved = form.save(commit=False)
            if not saved.pk:
                saved.created_by = request.user
            saved.save()
            form.save_m2m()
            messages.success(request, f'Segment "{saved.name}" saved ({saved.recipient_count} recipients).')
            return redirect('admin:growth-email-segments')
        messages.error(request, 'Correct the highlighted segment fields.')
    else:
        form = AudienceSegmentForm(instance=segment)
    return render(request, 'admin/growth_center/email/segment_editor.html', _context(request, 'Edit Audience Segment' if segment else 'New Audience Segment', form=form, segment=segment))


@staff_member_required
@require_POST
def email_segment_action(request, segment_key):
    segment = get_object_or_404(AudienceSegment, segment_key=segment_key)
    action = request.POST.get('action', '')
    if action == 'toggle':
        segment.is_active = not segment.is_active
        segment.save(update_fields=['is_active', 'updated_at'])
        messages.success(request, f'Segment "{segment.name}" updated.')
    elif action == 'duplicate':
        segment.pk = None
        segment.segment_key = ''
        segment.name = f'{segment.name} (copy)'
        segment.created_by = request.user
        segment.save()
        messages.success(request, 'Segment duplicated.')
    elif action == 'delete':
        if EmailCampaign.objects.filter(segment=segment).exists():
            messages.error(request, 'This segment is used by a campaign and cannot be deleted.')
        else:
            segment.delete()
            messages.success(request, 'Segment deleted.')
    else:
        messages.error(request, 'Unknown segment action.')
    return redirect('admin:growth-email-segments')


@staff_member_required
def email_automations(request):
    queryset = EmailAutomation.objects.select_related('template', 'segment').order_by('-updated_at')
    return render(request, 'admin/growth_center/email/automations.html', _context(request, 'Automated Emails', automations=_page(request, queryset)))


@staff_member_required
def email_automation_editor(request, automation_key=None):
    automation = get_object_or_404(EmailAutomation, automation_key=automation_key) if automation_key else None
    if request.method == 'POST':
        form = EmailAutomationForm(request.POST, instance=automation)
        if form.is_valid():
            saved = form.save(commit=False)
            if not saved.pk:
                saved.created_by = request.user
            saved.save()
            messages.success(request, f'Automation "{saved.name}" saved.')
            return redirect('admin:growth-email-automations')
        messages.error(request, 'Correct the highlighted automation fields.')
    else:
        form = EmailAutomationForm(instance=automation)
    return render(request, 'admin/growth_center/email/automation_editor.html', _context(request, 'Edit Automation' if automation else 'New Automation', form=form, automation=automation))


@staff_member_required
@require_POST
def email_automation_action(request, automation_key):
    automation = get_object_or_404(EmailAutomation, automation_key=automation_key)
    action = request.POST.get('action', '')
    if action == 'toggle':
        automation.is_active = not automation.is_active
        automation.save(update_fields=['is_active', 'updated_at'])
        messages.success(request, f'Automation "{automation.name}" updated.')
    elif action == 'run':
        run_automation(automation.trigger, request=request, recipients=list(automation.segment.get_recipients()) if automation.segment else None)
        messages.success(request, 'Automation executed for eligible subscribers.')
    elif action == 'delete':
        automation.delete()
        messages.success(request, 'Automation deleted.')
    else:
        messages.error(request, 'Unknown automation action.')
    return redirect('admin:growth-email-automations')


@staff_member_required
def email_announcements(request):
    queryset = PlanAnnouncement.objects.select_related('campaign').order_by('-created_at')
    status = request.GET.get('status', '')
    if status:
        queryset = queryset.filter(status=status)
    context = _context(
        request,
        'Plan Announcements',
        announcements=_page(request, queryset),
        status_filter=status,
        status_choices=PlanAnnouncement.STATUS_CHOICES,
    )
    return render(request, 'admin/growth_center/email/announcements.html', context)


@staff_member_required
def email_announcement_editor(request, announcement_key):
    announcement = get_object_or_404(PlanAnnouncement, announcement_key=announcement_key)
    if request.method == 'POST':
        form = PlanAnnouncementForm(request.POST, instance=announcement)
        if form.is_valid():
            form.save()
            messages.success(request, 'Announcement updated.')
            return redirect('admin:growth-email-announcements')
        messages.error(request, 'Correct the highlighted announcement fields.')
    else:
        form = PlanAnnouncementForm(instance=announcement)
    return render(request, 'admin/growth_center/email/announcement_editor.html', _context(request, 'Edit Plan Announcement', form=form, announcement=announcement))


@staff_member_required
@require_POST
def email_announcement_action(request, announcement_key):
    announcement = get_object_or_404(PlanAnnouncement, announcement_key=announcement_key)
    action = request.POST.get('action', '')
    try:
        if action in {'prepare', 'approve'}:
            campaign = announcement.campaign or create_campaign_from_announcement(announcement, request.user)
            if action == 'approve':
                _campaign_approve(campaign, request)
                announcement.status = 'ready'
                announcement.save(update_fields=['status', 'updated_at'])
            messages.success(request, f'Campaign "{campaign.name}" is ready and approved.' if action == 'approve' else 'Campaign generated. Review it before approval.')
        elif action == 'send':
            campaign = announcement.campaign or create_campaign_from_announcement(announcement, request.user)
            _campaign_approve(campaign, request)
            result = send_campaign(campaign, request=request)
            announcement.status = 'sent'
            announcement.save(update_fields=['status', 'updated_at'])
            messages.success(request, f'Announcement sent: {result["sent"]} delivered, {result["failed"]} failed.')
        elif action == 'archive':
            announcement.status = 'archived'
            announcement.save(update_fields=['status', 'updated_at'])
            messages.success(request, 'Announcement archived.')
        else:
            raise ValueError('Unknown announcement action.')
    except Exception as error:
        messages.error(request, str(error))
    return redirect('admin:growth-email-announcements')


@staff_member_required
def email_analytics(request):
    sends = EmailSend.objects.order_by('-created_at')
    days = int(request.GET.get('days', 30) or 30)
    days = min(max(days, 7), 365)
    start = timezone.now() - timedelta(days=days)
    recent = sends.filter(created_at__gte=start)
    daily = defaultdict(lambda: {'sent': 0, 'failed': 0, 'opens': 0, 'clicks': 0})
    for send in recent.values('sent_at', 'status', 'opened_at', 'clicked_at'):
        day = (send['sent_at'] or send['opened_at'] or timezone.now()).date().isoformat()
        if send['status'] == 'sent':
            daily[day]['sent'] += 1
        elif send['status'] == 'failed':
            daily[day]['failed'] += 1
        if send['opened_at']:
            daily[day]['opens'] += 1
        if send['clicked_at']:
            daily[day]['clicks'] += 1
    chart = [{'date': day, **daily[day]} for day in sorted(daily)]
    campaign_rows = EmailCampaign.objects.annotate(
        total_sends=Count('sends', filter=Q(sends__status='sent')),
        total_opens=Count('sends', filter=Q(sends__opened_at__isnull=False)),
        total_clicks=Count('sends', filter=Q(sends__clicked_at__isnull=False)),
    ).order_by('-created_at')[:20]
    for campaign in campaign_rows:
        campaign.open_rate = round((campaign.total_opens / campaign.total_sends * 100), 1) if campaign.total_sends else 0
    context = _context(
        request,
        'Email Analytics',
        chart=chart,
        days=days,
        total_sent=sends.filter(status='sent').count(),
        total_failed=sends.filter(status='failed').count(),
        total_opens=sends.filter(opened_at__isnull=False).count(),
        total_clicks=sends.filter(clicked_at__isnull=False).count(),
        campaign_rows=campaign_rows,
    )
    return render(request, 'admin/growth_center/email/analytics.html', context)


@staff_member_required
def email_history(request):
    queryset = EmailSend.objects.select_related('campaign', 'recipient').order_by('-created_at')
    status = request.GET.get('status', '')
    purpose = request.GET.get('purpose', '')
    if status:
        queryset = queryset.filter(status=status)
    if purpose:
        queryset = queryset.filter(purpose=purpose)
    context = _context(
        request,
        'Email Sending History',
        sends=_page(request, queryset, per_page=40),
        status_filter=status,
        purpose_filter=purpose,
        status_choices=EmailSend.STATUS_CHOICES,
        purpose_choices=EmailSend.PURPOSE_CHOICES,
    )
    return render(request, 'admin/growth_center/email/history.html', context)


@staff_member_required
@require_POST
def email_send_retry(request, send_id):
    send = get_object_or_404(EmailSend, pk=send_id, status='failed')
    from .email_service import deliver_email

    campaign = send.campaign
    html = '<p>Retried delivery for a previously failed message.</p>'
    record, result = deliver_email(
        subject=send.subject,
        html_body=html,
        text_body=send.subject,
        recipient=send.email,
        purpose=send.purpose,
        dedupe_key=f'retry:{send.pk}:{uuid.uuid4().hex[:8]}',
        campaign=campaign,
        user=send.recipient,
    )
    messages.success(request, 'Email retried successfully.' if result == 'sent' else 'Retry failed. Check the email settings.')
    return redirect('admin:growth-email-history')


@staff_member_required
def email_settings_view(request):
    config = EmailSettings.load()
    if request.method == 'POST':
        form = EmailSettingsForm(request.POST, instance=config)
        if form.is_valid():
            form.save()
            messages.success(request, 'Email settings saved.')
            return redirect('admin:growth-email-settings')
        messages.error(request, 'Correct the highlighted email settings.')
    else:
        form = EmailSettingsForm(instance=config)
    context = _context(request, 'Email Settings', form=form, config=config, smtp=_smtp_status(), site_url=site_url(request))
    return render(request, 'admin/growth_center/email/settings.html', context)


@staff_member_required
def user_data(request):
    from core.models import CustomerProfile

    queryset = CustomerProfile.objects.select_related('user').order_by('-updated_at')
    form = UserDataFilterForm(request.GET or None)
    if form.is_valid():
        data = form.cleaned_data
        if data.get('q'):
            queryset = queryset.filter(
                Q(user__email__icontains=data['q']) |
                Q(user__first_name__icontains=data['q']) |
                Q(user__last_name__icontains=data['q']) |
                Q(phone__icontains=data['q'])
            )
        if data.get('consent') == 'yes':
            queryset = queryset.filter(marketing_consent=True, unsubscribed_at__isnull=True)
        elif data.get('consent') == 'no':
            queryset = queryset.filter(Q(marketing_consent=False) | Q(unsubscribed_at__isnull=False))
        if data.get('verified') == 'yes':
            queryset = queryset.filter(email_verified_at__isnull=False)
        elif data.get('verified') == 'no':
            queryset = queryset.filter(email_verified_at__isnull=True)
        if data.get('source'):
            queryset = queryset.filter(source=data['source'])
        if data.get('plan') == 'wordpress':
            queryset = queryset.filter(tags__icontains='wordpress')
        elif data.get('plan') == 'excel':
            queryset = queryset.filter(tags__icontains='excel')
        if data.get('from_date'):
            queryset = queryset.filter(user__date_joined__date__gte=data['from_date'])
        if data.get('to_date'):
            queryset = queryset.filter(user__date_joined__date__lte=data['to_date'])
    context = _context(
        request,
        'User Data',
        profiles=_page(request, queryset),
        filter_form=form,
        total_users=get_user_model().objects.count(),
        opted_in=CustomerProfile.objects.filter(marketing_consent=True, unsubscribed_at__isnull=True).count(),
        verified=CustomerProfile.objects.filter(email_verified_at__isnull=False).count(),
    )
    return render(request, 'admin/growth_center/email/user_data.html', context)


@staff_member_required
def user_data_detail(request, user_id):
    user = get_object_or_404(get_user_model().objects.select_related('customer_profile'), pk=user_id)
    sends = EmailSend.objects.filter(recipient=user).order_by('-created_at')[:20]
    context = _context(request, f'User Data: {user.email}', account=user, profile=user.customer_profile, sends=sends)
    return render(request, 'admin/growth_center/email/user_data_detail.html', context)


@staff_member_required
@require_POST
def user_data_action(request, user_id):
    user = get_object_or_404(get_user_model(), pk=user_id)
    profile = user.customer_profile
    action = request.POST.get('action', '')
    if action == 'verify':
        profile.email_verified_at = timezone.now()
        profile.save(update_fields=['email_verified_at', 'updated_at'])
        messages.success(request, 'Email marked as verified.')
    elif action == 'consent':
        profile.set_marketing_consent(not profile.is_subscribed, source='admin')
        messages.success(request, 'Marketing consent updated.')
    elif action == 'tag':
        tags = [tag.strip().lower() for tag in request.POST.get('tags', '').split(',') if tag.strip()]
        profile.tags = ', '.join(dict.fromkeys(profile.tag_list + tags))
        profile.save(update_fields=['tags', 'updated_at'])
        messages.success(request, 'Tags updated.')
    else:
        messages.error(request, 'Unknown user data action.')
    return redirect('admin:growth-user-data-detail', user_id=user.pk)
