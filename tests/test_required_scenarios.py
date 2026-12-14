"""
The six test scenarios required by the assignment, exercised end to end through
the public API. Time is controlled with time-machine; nothing sleeps.
"""

from datetime import timedelta

import pytest

pytestmark = pytest.mark.django_db

RATE = "50.00"


@pytest.fixture
def provider(api):
    return api.register("astro_ravi", role="PROVIDER", rate_per_minute=RATE)


@pytest.fixture
def user(api):
    return api.register("seeker")


def accepted_session(user, provider) -> int:
    """Create a session with the provider and have the provider accept it."""
    created = user.post("/api/v1/sessions/", {"provider_id": provider.account["id"]}, format="json")
    assert created.status_code == 201, created.json()
    session_id = created.json()["id"]
    accepted = provider.post(f"/api/v1/sessions/{session_id}/accept/")
    assert accepted.status_code == 200, accepted.json()
    return session_id


def balance(client) -> str:
    return client.get("/api/v1/wallet/").json()["balance"]


# 1. Insufficient balance -------------------------------------------------------------


def test_1_user_with_less_than_five_minutes_of_balance_cannot_start(api, user, provider):
    api.recharge(user, "249.99")  # 5 minutes at 50.00 would need 250.00
    session_id = accepted_session(user, provider)

    response = user.post(f"/api/v1/sessions/{session_id}/start/")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "insufficient_balance"
    assert user.get(f"/api/v1/sessions/{session_id}/").json()["status"] == "accepted_by_provider"
    assert balance(user) == "249.99"


# 2. Happy path -----------------------------------------------------------------------


def test_2_happy_path_bills_two_minutes(api, user, provider, clock):
    api.recharge(user, "500.00")
    session_id = accepted_session(user, provider)

    started = user.post(f"/api/v1/sessions/{session_id}/start/").json()
    assert (started["status"], started["billed_minutes"]) == ("in_progress", 1)

    clock.shift(timedelta(seconds=90))  # minute 2 has begun
    billed = user.post(f"/api/v1/sessions/{session_id}/bill/").json()
    assert billed["minutes_charged"] == 1

    clock.shift(timedelta(seconds=20))  # 1:50, still inside minute 2
    ended = user.post(f"/api/v1/sessions/{session_id}/end/").json()

    assert ended["status"] == "completed"
    assert (ended["ended_by"], ended["end_reason"]) == ("user", "user_ended")
    assert (ended["billed_minutes"], ended["billed_amount"]) == (2, "100.00")
    assert ended["actual_seconds"] == 110
    assert balance(user) == "400.00"  # 500.00 - 2 x 50.00


# 3. Balance runs out -----------------------------------------------------------------


def test_3_session_ends_automatically_when_the_next_minute_cannot_be_paid(
    api, user, provider, clock
):
    api.recharge(user, "290.00")
    session_id = accepted_session(user, provider)
    user.post(f"/api/v1/sessions/{session_id}/start/")  # minute 1 -> 240.00

    clock.shift(timedelta(seconds=1))
    for _ in range(4):  # minutes 2-5, billed on time at 1:01 .. 4:01
        clock.shift(timedelta(minutes=1))
        user.post(f"/api/v1/sessions/{session_id}/bill/")
    assert balance(user) == "40.00"  # the PDF's example: 40.00 left, rate 50.00

    clock.shift(timedelta(minutes=1))  # minute 6 begins and cannot be paid
    response = user.post(f"/api/v1/sessions/{session_id}/bill/")

    session = response.json()["session"]
    assert response.status_code == 200
    assert session["status"] == "completed"
    assert (session["ended_by"], session["end_reason"]) == ("system", "insufficient_balance")
    assert (session["billed_minutes"], session["actual_seconds"]) == (5, 301)
    assert balance(user) == "40.00"  # unchanged; never negative


# 4. Invalid state transition ------------------------------------------------------------


def test_4_ending_a_session_before_it_starts_returns_400(api, user, provider):
    session_id = accepted_session(user, provider)

    response = user.post(f"/api/v1/sessions/{session_id}/end/")

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "invalid_transition"
    assert "accepted_by_provider" in error["message"]
    assert user.get(f"/api/v1/sessions/{session_id}/").json()["status"] == "accepted_by_provider"


# 5. Duplicate recharge callback -----------------------------------------------------------


def test_5_duplicate_success_callback_credits_the_wallet_once(api, user):
    reference = user.post("/api/v1/recharges/", {"amount": "500.00"}, format="json").json()[
        "reference"
    ]

    first = api.callback(reference, "success")
    second = api.callback(reference, "success")

    assert (first.status_code, second.status_code) == (200, 200)
    assert first.json()["already_processed"] is False
    assert second.json()["already_processed"] is True
    assert balance(user) == "500.00"


# 6. Duplicate billing -----------------------------------------------------------------------


def test_6_billing_the_same_minute_twice_charges_once(api, user, provider, clock):
    api.recharge(user, "500.00")
    session_id = accepted_session(user, provider)
    user.post(f"/api/v1/sessions/{session_id}/start/")  # minute 1 -> 450.00

    clock.shift(timedelta(seconds=70))  # inside minute 2
    first = user.post(f"/api/v1/sessions/{session_id}/bill/").json()
    second = user.post(f"/api/v1/sessions/{session_id}/bill/").json()

    assert (first["minutes_charged"], second["minutes_charged"]) == (1, 0)
    assert second["session"]["billed_minutes"] == 2
    assert balance(user) == "400.00"
