from django.contrib.auth import get_user_model
from django.contrib.auth.backends import BaseBackend
from django.db.models import Q


class EmailBackend(BaseBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        identifier = (kwargs.get('email') or username or '').strip()
        if not identifier or not password:
            return None

        lookup = Q(email__iexact=identifier) if '@' in identifier else Q(username__iexact=identifier)
        user = get_user_model().objects.filter(lookup).first()
        if user is None or not user.check_password(password):
            return None
        if not getattr(user, 'is_active', False):
            return None
        return user

    def get_user(self, user_id):
        try:
            return get_user_model().objects.get(pk=user_id)
        except get_user_model().DoesNotExist:
            return None
