from django.urls import path

from . import auth_views

urlpatterns = [
    path('signup/', auth_views.signup, name='account_signup'),
    path('login/', auth_views.login_view, name='account_login'),
    path('logout/', auth_views.logout_view, name='account_logout'),
    path('nav-state/', auth_views.nav_state, name='account_nav_state'),
    path('dashboard/', auth_views.dashboard, name='account_dashboard'),
    path('profile/', auth_views.profile_settings, name='account_profile'),
    path('preferences/', auth_views.preferences, name='account_preferences'),
    path('password/change/', auth_views.change_password, name='account_password_change'),
    path('password/reset/', auth_views.password_reset, name='password_reset'),
    path('password/reset/done/', auth_views.password_reset_done_view, name='password_reset_done'),
    path('password/reset/<uidb64>/<token>/', auth_views.password_reset_confirm, name='password_reset_confirm'),
    path('password/reset/complete/', auth_views.password_reset_complete, name='password_reset_complete'),
    path('verify/<token>/', auth_views.verify_email, name='account_verify_email'),
    path('verify/resend/', auth_views.resend_verification, name='account_resend_verification'),
    path('unsubscribe/<token>/', auth_views.unsubscribe, name='account_unsubscribe'),
]
