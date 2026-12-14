from decimal import Decimal
from itertools import count

import pytest

from accounts.models import ProviderProfile, User
from wallet.models import Wallet


@pytest.fixture(autouse=True)
def fast_password_hashing(settings):
    """Production hashers are deliberately slow; tests don't need that."""
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture
def make_user(db):
    """Create a USER account with a wallet holding `balance`."""

    numbers = count(1)

    def _make(username: str | None = None, balance: str = "0.00") -> User:
        username = username or f"seeker{next(numbers)}"
        user = User.objects.create_user(username=username, password="pass", role=User.Role.USER)
        Wallet.objects.create(user=user, balance=Decimal(balance))
        return user

    return _make


@pytest.fixture
def make_provider(db):
    """Create a PROVIDER account with a profile charging `rate` per minute."""

    def _make(username: str = "astrologer", rate: str = "50.00") -> ProviderProfile:
        user = User.objects.create_user(username=username, password="pass", role=User.Role.PROVIDER)
        return ProviderProfile.objects.create(user=user, rate_per_minute=Decimal(rate))

    return _make
