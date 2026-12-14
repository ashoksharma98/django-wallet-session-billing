import json
from datetime import UTC, datetime
from decimal import Decimal
from itertools import count

import pytest
from rest_framework.test import APIClient

from accounts.models import ProviderProfile, User
from payments import signing
from wallet.models import Wallet

T0 = datetime(2026, 12, 14, 10, 0, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def fast_password_hashing(settings):
    """Production hashers are deliberately slow; tests don't need that."""
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture
def clock(time_machine):
    """Frozen time starting at T0; move it with clock.shift(timedelta(...))."""
    time_machine.move_to(T0, tick=False)
    return time_machine


# --- Model-level factories -----------------------------------------------------------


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


# --- API helpers -----------------------------------------------------------------------


class Api:
    """A thin client for the public API, so tests read like the API reference."""

    def __init__(self):
        self.client = APIClient()

    def register(self, username: str, role: str = "USER", **extra) -> APIClient:
        """Sign up through the API and return a client authenticated as that account."""
        payload = {"username": username, "password": "s3cret-pass-123", "role": role, **extra}
        response = self.client.post("/api/v1/auth/register/", payload, format="json")
        assert response.status_code == 201, response.json()
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {response.json()['token']}")
        client.account = response.json()
        return client

    def callback(self, reference: str, status: str = "success", signature: str | None = None):
        """Send a recharge callback, signed with the server's secret unless told otherwise."""
        body = json.dumps({"reference": reference, "status": status}).encode()
        return self.client.post(
            "/api/v1/recharges/callback/",
            data=body,
            content_type="application/json",
            HTTP_X_SIGNATURE=signing.sign(body) if signature is None else signature,
        )

    def recharge(self, user_client: APIClient, amount: str) -> str:
        """Recharge a user's wallet end to end; returns the recharge reference."""
        response = user_client.post("/api/v1/recharges/", {"amount": amount}, format="json")
        assert response.status_code == 201, response.json()
        reference = response.json()["reference"]
        assert self.callback(reference).status_code == 200
        return reference


@pytest.fixture
def api(db) -> Api:
    return Api()
