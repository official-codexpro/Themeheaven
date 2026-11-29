from django.contrib.auth import get_user_model
from django.contrib.auth.backends import BaseBackend
from django.contrib.auth.hashers import check_password, make_password
from django.db.models import Q

DUMMY_PASSWORD_HASH = make_password('themehaven-dummy-password')


class EmailBackend(BaseBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        identifier = (kwargs.get('email') or username or '').strip()
        if not identifier or not password:
            return None

        lookup = Q(email__iexact=identifier) if '@' in identifier else Q(username__iexact=identifier)
        user = get_user_model().objects.filter(lookup).first()
        if user is None:
            check_password(password, DUMMY_PASSWORD_HASH)
            return None
        if not check_password(password, user.password):
            return None
        if not getattr(user, 'is_active', False):
            return None
        return user

    def get_user(self, user_id):
        try:
            return get_user_model().objects.get(pk=user_id)
        except get_user_model().DoesNotExist:
            return None
