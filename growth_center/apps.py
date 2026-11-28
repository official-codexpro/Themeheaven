from django.apps import AppConfig


class GrowthCenterConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'growth_center'

    def ready(self):
        from . import email_signals
