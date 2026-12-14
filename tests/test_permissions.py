from types import SimpleNamespace

import pytest
from django.contrib.auth.models import AnonymousUser

from accounts.permissions import IsProvider, IsUser

pytestmark = pytest.mark.django_db


def allowed(permission, user) -> bool:
    return permission().has_permission(SimpleNamespace(user=user), view=None)


def test_is_user_admits_only_users(make_user, make_provider):
    assert allowed(IsUser, make_user())
    assert not allowed(IsUser, make_provider().user)
    assert not allowed(IsUser, AnonymousUser())


def test_is_provider_admits_only_providers(make_user, make_provider):
    assert allowed(IsProvider, make_provider().user)
    assert not allowed(IsProvider, make_user())
    assert not allowed(IsProvider, AnonymousUser())
