from django.urls import path

from . import email_tracking_views

urlpatterns = [
    path('track/open/<str:tracking_key>.gif', email_tracking_views.open_pixel, name='email_track_open'),
    path('track/click/<str:tracking_key>/', email_tracking_views.click_redirect, name='email_track_click'),
]
