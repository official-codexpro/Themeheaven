from django.urls import path

from . import email_views


def get_admin_urlpatterns(admin_site):
    view = admin_site.admin_view
    return [
        path('growth-center/user-data/', view(email_views.user_data), name='growth-center-user-data'),
        path('growth-center/user-data/<int:user_id>/', view(email_views.user_data_detail), name='growth-user-data-detail'),
        path('growth-center/user-data/<int:user_id>/action/', view(email_views.user_data_action), name='growth-user-data-action'),
        path('growth-center/email/', view(email_views.email_dashboard), name='growth-email-dashboard'),
        path('growth-center/email/campaigns/', view(email_views.email_campaigns), name='growth-email-campaigns'),
        path('growth-center/email/campaigns/create/', view(email_views.email_campaign_editor), name='growth-email-campaign-create'),
        path('growth-center/email/campaigns/<slug:campaign_key>/', view(email_views.email_campaign_detail), name='growth-email-campaign-detail'),
        path('growth-center/email/campaigns/<slug:campaign_key>/edit/', view(email_views.email_campaign_editor), name='growth-email-campaign-edit'),
        path('growth-center/email/campaigns/<slug:campaign_key>/action/', view(email_views.email_campaign_action), name='growth-email-campaign-action'),
        path('growth-center/email/templates/', view(email_views.email_templates), name='growth-email-templates'),
        path('growth-center/email/templates/create/', view(email_views.email_template_editor), name='growth-email-template-create'),
        path('growth-center/email/templates/<slug:template_key>/edit/', view(email_views.email_template_editor), name='growth-email-template-edit'),
        path('growth-center/email/templates/<slug:template_key>/action/', view(email_views.email_template_action), name='growth-email-template-action'),
        path('growth-center/email/subscribers/', view(email_views.email_subscribers), name='growth-email-subscribers'),
        path('growth-center/email/subscribers/<int:user_id>/action/', view(email_views.email_subscriber_action), name='growth-email-subscriber-action'),
        path('growth-center/email/segments/', view(email_views.email_segments), name='growth-email-segments'),
        path('growth-center/email/segments/create/', view(email_views.email_segment_editor), name='growth-email-segment-create'),
        path('growth-center/email/segments/<slug:segment_key>/edit/', view(email_views.email_segment_editor), name='growth-email-segment-edit'),
        path('growth-center/email/segments/<slug:segment_key>/action/', view(email_views.email_segment_action), name='growth-email-segment-action'),
        path('growth-center/email/automations/', view(email_views.email_automations), name='growth-email-automations'),
        path('growth-center/email/automations/create/', view(email_views.email_automation_editor), name='growth-email-automation-create'),
        path('growth-center/email/automations/<slug:automation_key>/edit/', view(email_views.email_automation_editor), name='growth-email-automation-edit'),
        path('growth-center/email/automations/<slug:automation_key>/action/', view(email_views.email_automation_action), name='growth-email-automation-action'),
        path('growth-center/email/announcements/', view(email_views.email_announcements), name='growth-email-announcements'),
        path('growth-center/email/announcements/<slug:announcement_key>/edit/', view(email_views.email_announcement_editor), name='growth-email-announcement-edit'),
        path('growth-center/email/announcements/<slug:announcement_key>/action/', view(email_views.email_announcement_action), name='growth-email-announcement-action'),
        path('growth-center/email/analytics/', view(email_views.email_analytics), name='growth-email-analytics'),
        path('growth-center/email/history/', view(email_views.email_history), name='growth-email-history'),
        path('growth-center/email/history/<int:send_id>/retry/', view(email_views.email_send_retry), name='growth-email-send-retry'),
        path('growth-center/email/settings/', view(email_views.email_settings_view), name='growth-email-settings'),
    ]
