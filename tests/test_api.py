"""API behaviour beyond the six required scenarios: auth, roles, errors, edge cases."""

from datetime import timedelta

import pytest

pytestmark = pytest.mark.django_db


@pytest.fixture
def provider(api):
    return api.register("astro_ravi", role="PROVIDER", rate_per_minute="50.00")


@pytest.fixture
def user(api):
    return api.register("seeker")


def error_code(response) -> str:
    return response.json()["error"]["code"]


def book(user, provider) -> int:
    session_id = user.post(
        "/api/v1/sessions/", {"provider_id": provider.account["id"]}, format="json"
    ).json()["id"]
    provider.post(f"/api/v1/sessions/{session_id}/accept/")
    return session_id


# --- Auth ---------------------------------------------------------------------------


def test_register_returns_a_token_and_login_returns_the_same(api):
    registered = api.register("seeker")
    login = api.client.post(
        "/api/v1/auth/login/", {"username": "seeker", "password": "s3cret-pass-123"}
    )
    assert login.status_code == 200
    assert registered.account["role"] == "USER"
    assert login.json()["token"] == registered.account["token"]


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param({"role": "PROVIDER"}, id="provider-without-rate"),
        pytest.param({"role": "USER", "rate_per_minute": "10.00"}, id="user-with-rate"),
        pytest.param({"role": "PROVIDER", "rate_per_minute": "0.00"}, id="zero-rate"),
        pytest.param({"role": "ADMIN"}, id="unknown-role"),
        pytest.param({"role": "USER", "password": "123"}, id="weak-password"),
    ],
)
def test_register_rejects_invalid_input(api, payload):
    body = {"username": "x", "password": "s3cret-pass-123", **payload}
    response = api.client.post("/api/v1/auth/register/", body, format="json")
    assert response.status_code == 400
    assert error_code(response) == "validation_error"


def test_register_rejects_a_taken_username(api):
    api.register("seeker")
    body = {"username": "seeker", "password": "s3cret-pass-123", "role": "USER"}
    response = api.client.post("/api/v1/auth/register/", body, format="json")
    assert response.status_code == 400
    assert "username" in response.json()["error"]["details"]


def test_bad_login_is_a_validation_error(api):
    response = api.client.post("/api/v1/auth/login/", {"username": "nobody", "password": "x"})
    assert response.status_code == 400
    assert error_code(response) == "validation_error"


def test_requests_without_a_token_get_401(api):
    response = api.client.get("/api/v1/wallet/")
    assert response.status_code == 401
    assert error_code(response) == "not_authenticated"


# --- Role gates ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "who"),
    [
        ("get", "/api/v1/wallet/", "provider"),
        ("post", "/api/v1/recharges/", "provider"),
        ("get", "/api/v1/providers/", "provider"),
        ("post", "/api/v1/sessions/", "provider"),
        ("patch", "/api/v1/providers/me/", "user"),
    ],
)
def test_wrong_role_gets_403(user, provider, method, path, who):
    client = {"user": user, "provider": provider}[who]
    response = getattr(client, method)(path, {}, format="json")
    assert response.status_code == 403
    assert error_code(response) == "not_allowed"


# --- Providers ---------------------------------------------------------------------------


def test_provider_list_shows_rate_and_busy_flag(api, user, provider):
    api.recharge(user, "500.00")
    listed = user.get("/api/v1/providers/").json()["results"]
    assert listed == [
        {
            "id": provider.account["id"],
            "username": "astro_ravi",
            "rate_per_minute": "50.00",
            "is_busy": False,
        }
    ]

    session_id = book(user, provider)
    user.post(f"/api/v1/sessions/{session_id}/start/")
    assert user.get("/api/v1/providers/").json()["results"][0]["is_busy"] is True

    user.post(f"/api/v1/sessions/{session_id}/end/")
    assert user.get("/api/v1/providers/").json()["results"][0]["is_busy"] is False


def test_rate_change_does_not_affect_a_running_session(api, user, provider, clock):
    api.recharge(user, "500.00")
    session_id = book(user, provider)
    user.post(f"/api/v1/sessions/{session_id}/start/")

    updated = provider.patch("/api/v1/providers/me/", {"rate_per_minute": "80.00"}, format="json")
    assert updated.json()["rate_per_minute"] == "80.00"

    clock.shift(timedelta(seconds=90))
    session = user.post(f"/api/v1/sessions/{session_id}/bill/").json()["session"]
    assert session["rate_per_minute"] == "50.00"
    assert user.get("/api/v1/wallet/").json()["balance"] == "400.00"


def test_rate_update_must_be_positive(provider):
    response = provider.patch("/api/v1/providers/me/", {"rate_per_minute": "0"}, format="json")
    assert response.status_code == 400


# --- Recharge callback ---------------------------------------------------------------------


@pytest.mark.parametrize("signature", ["", "0" * 64], ids=["missing", "wrong"])
def test_callback_with_bad_signature_is_rejected_and_credits_nothing(api, user, signature):
    reference = user.post("/api/v1/recharges/", {"amount": "500.00"}, format="json").json()[
        "reference"
    ]
    response = api.callback(reference, signature=signature)
    assert response.status_code == 403
    assert error_code(response) == "invalid_signature"
    assert user.get("/api/v1/wallet/").json()["balance"] == "0.00"


def test_callback_for_unknown_reference_is_404(api):
    response = api.callback("8f14e45f-ceea-467a-9575-8f1d2c3b4a5e")
    assert response.status_code == 404


def test_failed_callback_credits_nothing(api, user):
    reference = user.post("/api/v1/recharges/", {"amount": "500.00"}, format="json").json()[
        "reference"
    ]
    response = api.callback(reference, status="failed")
    assert response.json() == {
        "reference": reference,
        "status": "failed",
        "already_processed": False,
    }
    assert user.get("/api/v1/wallet/").json()["balance"] == "0.00"


def test_recharge_amount_must_be_positive(user):
    response = user.post("/api/v1/recharges/", {"amount": "0.00"}, format="json")
    assert response.status_code == 400


# --- Sessions ------------------------------------------------------------------------------


def test_session_representation_while_in_progress(api, user, provider, clock):
    api.recharge(user, "300.00")
    session_id = book(user, provider)

    before = user.get(f"/api/v1/sessions/{session_id}/").json()
    assert before["paid_until"] is None
    assert before["next_minute_affordable"] is None
    assert (before["ended_by"], before["end_reason"]) == (None, None)

    session = user.post(f"/api/v1/sessions/{session_id}/start/").json()
    assert session["paid_until"] == "2026-12-14T10:01:00Z"
    assert session["next_minute_affordable"] is True
    assert session["provider"] == {"id": provider.account["id"], "username": "astro_ravi"}
    assert session["billed_amount"] == "50.00"


def test_create_without_provider_then_assign(user, provider):
    created = user.post("/api/v1/sessions/", {}, format="json").json()
    assert (created["status"], created["provider"]) == ("unassigned", None)

    assigned = user.post(
        f"/api/v1/sessions/{created['id']}/assign/",
        {"provider_id": provider.account["id"]},
        format="json",
    )
    assert assigned.json()["status"] == "assigned"


def test_create_with_unknown_provider_is_a_validation_error(user):
    response = user.post("/api/v1/sessions/", {"provider_id": 999_999}, format="json")
    assert response.status_code == 400
    assert error_code(response) == "validation_error"


def test_sessions_are_visible_only_to_their_participants(api, user, provider):
    session_id = book(user, provider)
    stranger = api.register("stranger")

    assert [s["id"] for s in user.get("/api/v1/sessions/").json()["results"]] == [session_id]
    assert [s["id"] for s in provider.get("/api/v1/sessions/").json()["results"]] == [session_id]
    assert stranger.get("/api/v1/sessions/").json()["results"] == []
    assert stranger.get(f"/api/v1/sessions/{session_id}/").status_code == 404
    assert stranger.post(f"/api/v1/sessions/{session_id}/start/").status_code == 404


def test_provider_cannot_start_a_session(user, provider):
    response = provider.post(f"/api/v1/sessions/{book(user, provider)}/start/")
    assert response.status_code == 403
    assert error_code(response) == "not_allowed"


def test_provider_busy_with_another_user(api, user, provider):
    other = api.register("seeker2")
    for client in (user, other):
        api.recharge(client, "500.00")
    first, second = book(user, provider), book(other, provider)
    user.post(f"/api/v1/sessions/{first}/start/")

    response = other.post(f"/api/v1/sessions/{second}/start/")
    assert response.status_code == 400
    assert error_code(response) == "provider_busy"


def test_user_cannot_start_a_second_session(api, user, provider):
    second_provider = api.register("astro_two", role="PROVIDER", rate_per_minute="40.00")
    api.recharge(user, "1000.00")
    first, second = book(user, provider), book(user, second_provider)
    user.post(f"/api/v1/sessions/{first}/start/")

    response = user.post(f"/api/v1/sessions/{second}/start/")
    assert response.status_code == 400
    assert error_code(response) == "active_session_exists"


def test_provider_reject_and_user_cancel(user, provider):
    created = user.post(
        "/api/v1/sessions/", {"provider_id": provider.account["id"]}, format="json"
    ).json()
    rejected = provider.post(f"/api/v1/sessions/{created['id']}/reject/").json()
    assert (rejected["status"], rejected["end_reason"]) == ("cancelled", "provider_rejected")

    cancelled = user.post(f"/api/v1/sessions/{book(user, provider)}/cancel/").json()
    assert (cancelled["status"], cancelled["end_reason"]) == ("cancelled", "user_cancelled")


def test_provider_can_end_a_session(api, user, provider, clock):
    api.recharge(user, "500.00")
    session_id = book(user, provider)
    user.post(f"/api/v1/sessions/{session_id}/start/")
    clock.shift(timedelta(seconds=30))

    ended = provider.post(f"/api/v1/sessions/{session_id}/end/").json()
    assert (ended["ended_by"], ended["end_reason"]) == ("provider", "provider_ended")


def test_billing_a_finished_session_is_an_invalid_transition(api, user, provider):
    api.recharge(user, "500.00")
    session_id = book(user, provider)
    user.post(f"/api/v1/sessions/{session_id}/start/")
    user.post(f"/api/v1/sessions/{session_id}/end/")

    response = user.post(f"/api/v1/sessions/{session_id}/bill/")
    assert response.status_code == 400
    assert error_code(response) == "invalid_transition"


# --- Robustness (regressions found in QA) ----------------------------------------------


def test_non_ascii_signature_is_rejected_not_a_server_error(api, user):
    reference = user.post("/api/v1/recharges/", {"amount": "10.00"}, format="json").json()[
        "reference"
    ]
    response = api.callback(reference, signature="ééé")
    assert response.status_code == 403
    assert error_code(response) == "invalid_signature"


@pytest.mark.parametrize("amount", ["100000.01", "9999999999.99"])
def test_recharge_above_the_per_transaction_limit_is_rejected(user, amount):
    response = user.post("/api/v1/recharges/", {"amount": amount}, format="json")
    assert response.status_code == 400
    assert error_code(response) == "validation_error"


def test_rate_above_the_limit_is_rejected(api, provider):
    response = provider.patch(
        "/api/v1/providers/me/", {"rate_per_minute": "10000.01"}, format="json"
    )
    assert response.status_code == 400
    body = {
        "username": "p2",
        "password": "s3cret-pass-123",
        "role": "PROVIDER",
        "rate_per_minute": "99999.00",
    }
    assert api.client.post("/api/v1/auth/register/", body, format="json").status_code == 400


@pytest.mark.parametrize("provider_id", [0, -1, 2**63, 10**20])
def test_out_of_range_provider_id_is_a_validation_error(user, provider_id):
    response = user.post("/api/v1/sessions/", {"provider_id": provider_id}, format="json")
    assert response.status_code == 400
    assert error_code(response) == "validation_error"


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/api/v1/sessions"),  # missing trailing slash
        ("get", "/api/v1/sessions/abc/"),
        ("get", "/api/v1/nope/"),
        ("get", "/"),
    ],
)
def test_unknown_urls_get_a_json_404(user, method, path):
    response = getattr(user, method)(path, {}, format="json")
    assert response.status_code == 404
    assert response["Content-Type"] == "application/json"
    assert error_code(response) == "not_found"
