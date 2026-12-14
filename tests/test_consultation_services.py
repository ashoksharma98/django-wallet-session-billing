from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from django.core.management import call_command

from accounts.services import update_provider_rate
from common.exceptions import (
    ActiveSessionExists,
    InsufficientBalance,
    InvalidTransition,
    NotAllowed,
    NotFound,
    ProviderBusy,
    ValidationFailed,
)
from consultations import services
from consultations.models import ConsultationSession
from payments.services import initiate_recharge, process_callback
from wallet.models import WalletTransaction

pytestmark = pytest.mark.django_db

Status = ConsultationSession.Status
T0 = datetime(2026, 12, 14, 10, 0, 0, tzinfo=UTC)


@pytest.fixture
def clock(time_machine):
    time_machine.move_to(T0, tick=False)
    return time_machine


@pytest.fixture
def provider(make_provider):
    return make_provider(rate="50.00")


@pytest.fixture
def make_accepted(make_user, provider):
    """A session that is ready to start: created with a provider, then accepted."""

    def _make(balance: str, user=None, provider_profile=None):
        user = user or make_user(balance=balance)
        provider_profile = provider_profile or provider
        session = services.create_session(user=user, provider_id=provider_profile.pk)
        services.accept_session(session_id=session.pk, actor=provider_profile.user)
        return session

    return _make


def balance_of(session) -> Decimal:
    session.user.wallet.refresh_from_db()
    return session.user.wallet.balance


def start(session):
    return services.start_session(session_id=session.pk, actor=session.user)


def bill(session):
    return services.bill_session(session_id=session.pk, actor=session.user)


# --- Starting ----------------------------------------------------------------------


def test_cannot_start_with_less_than_five_minutes_of_balance(make_accepted):
    session = make_accepted(balance="249.99")
    with pytest.raises(InsufficientBalance):
        start(session)
    session.refresh_from_db()
    assert session.status == Status.ACCEPTED_BY_PROVIDER
    assert balance_of(session) == Decimal("249.99")
    assert not WalletTransaction.objects.exists()


def test_start_with_exactly_five_minutes_charges_minute_one(clock, make_accepted):
    session = start(make_accepted(balance="250.00"))
    assert session.status == Status.IN_PROGRESS
    assert (session.started_at, session.billed_minutes) == (T0, 1)
    assert session.rate_per_minute == Decimal("50.00")
    assert balance_of(session) == Decimal("200.00")


def test_rate_is_fixed_once_the_session_starts(clock, make_accepted, provider):
    session = start(make_accepted(balance="500.00"))
    update_provider_rate(profile=provider, rate_per_minute=Decimal("80.00"))

    clock.shift(timedelta(seconds=90))
    bill(session)

    session.refresh_from_db()
    assert session.rate_per_minute == Decimal("50.00")
    assert balance_of(session) == Decimal("400.00")  # 2 x 50, not 50 + 80


def test_user_cannot_have_two_sessions_in_progress(make_accepted, make_user, make_provider):
    user = make_user(balance="1000.00")
    start(make_accepted(balance="", user=user))
    second = make_accepted(balance="", user=user, provider_profile=make_provider("astro2"))
    with pytest.raises(ActiveSessionExists):
        start(second)


def test_provider_cannot_be_in_two_sessions(make_accepted):
    start(make_accepted(balance="1000.00"))
    with pytest.raises(ProviderBusy):
        start(make_accepted(balance="1000.00"))


# --- Billing ------------------------------------------------------------------------


def test_happy_path_two_minutes(clock, make_user, provider):
    user = make_user(balance="0.00")
    recharge = initiate_recharge(wallet=user.wallet, amount=Decimal("500.00"))
    process_callback(reference=str(recharge.reference), status="success")

    session = services.create_session(user=user, provider_id=provider.pk)
    services.accept_session(session_id=session.pk, actor=provider.user)
    start(session)  # minute 1 charged

    clock.shift(timedelta(seconds=90))
    assert bill(session).minutes_charged == 1  # minute 2

    clock.shift(timedelta(seconds=20))  # 1:50, still inside minute 2
    session = services.end_session(session_id=session.pk, actor=user)

    assert session.status == Status.COMPLETED
    assert (session.ended_by, session.end_reason) == ("user", "user_ended")
    assert (session.billed_minutes, session.actual_seconds) == (2, 110)
    assert balance_of(session) == Decimal("400.00")


def test_billing_twice_in_the_same_minute_charges_once(clock, make_accepted):
    session = start(make_accepted(balance="500.00"))
    clock.shift(timedelta(seconds=70))

    assert bill(session).minutes_charged == 1
    assert bill(session).minutes_charged == 0
    assert bill(session).minutes_charged == 0
    assert balance_of(session) == Decimal("400.00")
    assert WalletTransaction.objects.filter(session=session).count() == 2


def test_ending_at_exactly_three_minutes_bills_three(clock, make_accepted):
    session = start(make_accepted(balance="500.00"))
    clock.shift(timedelta(minutes=3))
    session = services.end_session(session_id=session.pk, actor=session.user)
    assert session.billed_minutes == 3
    assert balance_of(session) == Decimal("350.00")


def test_provider_can_end_and_is_recorded(clock, make_accepted, provider):
    session = start(make_accepted(balance="500.00"))
    clock.shift(timedelta(seconds=30))
    session = services.end_session(session_id=session.pk, actor=provider.user)
    assert (session.ended_by, session.end_reason) == ("provider", "provider_ended")


# --- Insufficient balance --------------------------------------------------------------


def test_system_ends_the_session_when_the_next_minute_cannot_be_paid(clock, make_accepted):
    session = start(make_accepted(balance="290.00"))  # 240 left after minute 1
    clock.shift(timedelta(seconds=1))
    for _ in range(4):  # at 1:01, 2:01, 3:01, 4:01: minutes 2-5, billed on time
        clock.shift(timedelta(minutes=1))
        bill(session)
    assert balance_of(session) == Decimal("40.00")

    clock.shift(timedelta(minutes=1))  # 5:01: minute 6 begins; 40 can't cover 50
    result = bill(session)

    session = result.session
    assert result.minutes_charged == 0
    assert session.status == Status.COMPLETED
    assert (session.ended_by, session.end_reason) == ("system", "insufficient_balance")
    assert (session.billed_minutes, session.actual_seconds) == (5, 301)
    assert balance_of(session) == Decimal("40.00")  # unchanged, never negative


def test_late_billing_charges_what_is_affordable_then_ends(clock, make_accepted):
    session = start(make_accepted(balance="290.00"))
    clock.shift(timedelta(minutes=5, seconds=30))  # nobody billed for 5.5 minutes

    result = bill(session)

    assert result.minutes_charged == 4  # minutes 2-5; minute 6 unaffordable
    assert result.session.status == Status.COMPLETED
    assert (result.session.billed_minutes, result.session.actual_seconds) == (5, 330)
    assert balance_of(session) == Decimal("40.00")


def test_user_ending_with_a_shortfall_keeps_their_end_reason(clock, make_accepted):
    session = start(make_accepted(balance="250.00"))
    session.user.wallet.__class__.objects.filter(pk=session.user.wallet.pk).update(
        balance=Decimal("0.00")
    )
    clock.shift(timedelta(seconds=90))  # minute 2 due but unaffordable

    session = services.end_session(session_id=session.pk, actor=session.user)

    assert (session.ended_by, session.end_reason) == ("user", "user_ended")
    assert (session.billed_minutes, session.actual_seconds) == (1, 90)


def test_recharge_during_a_session_lets_it_continue(clock, make_accepted):
    session = start(make_accepted(balance="250.00"))
    clock.shift(timedelta(seconds=1))
    for _ in range(4):  # minutes 2-5 at 1:01 .. 4:01
        clock.shift(timedelta(minutes=1))
        bill(session)
    assert balance_of(session) == Decimal("0.00")

    recharge = initiate_recharge(wallet=session.user.wallet, amount=Decimal("100.00"))
    process_callback(reference=str(recharge.reference), status="success")
    clock.shift(timedelta(minutes=1))  # 5:01: minute 6

    result = bill(session)
    assert result.minutes_charged == 1
    assert result.session.status == Status.IN_PROGRESS
    assert balance_of(session) == Decimal("50.00")


def test_recharge_after_a_system_end_does_not_reopen_the_session(clock, make_accepted):
    session = start(make_accepted(balance="250.00"))
    clock.shift(timedelta(minutes=5, seconds=1))
    assert bill(session).session.status == Status.COMPLETED

    recharge = initiate_recharge(wallet=session.user.wallet, amount=Decimal("100.00"))
    process_callback(reference=str(recharge.reference), status="success")

    session.refresh_from_db()
    assert session.status == Status.COMPLETED
    assert balance_of(session) == Decimal("100.00")


def test_management_command_bills_every_active_session(clock, make_accepted, capsys):
    session = start(make_accepted(balance="500.00"))
    clock.shift(timedelta(seconds=61))
    call_command("bill_active_sessions")
    assert "Charged 1 minute(s)" in capsys.readouterr().out
    session.refresh_from_db()
    assert session.billed_minutes == 2


# --- Lifecycle rules ---------------------------------------------------------------------


def test_create_with_provider_is_assigned_and_without_is_unassigned(make_user, provider):
    user = make_user()
    assert services.create_session(user=user).status == Status.UNASSIGNED
    assert services.create_session(user=user, provider_id=provider.pk).status == Status.ASSIGNED


def test_create_with_unknown_provider_creates_nothing(make_user):
    with pytest.raises(ValidationFailed):
        services.create_session(user=make_user(), provider_id=999_999)
    assert not ConsultationSession.objects.exists()


def test_ending_before_start_is_an_invalid_transition(make_accepted):
    session = make_accepted(balance="500.00")
    with pytest.raises(InvalidTransition):
        services.end_session(session_id=session.pk, actor=session.user)
    with pytest.raises(InvalidTransition):
        bill(session)


def test_in_progress_session_cannot_be_cancelled(make_accepted):
    session = start(make_accepted(balance="500.00"))
    with pytest.raises(InvalidTransition):
        services.cancel_session(session_id=session.pk, actor=session.user)


def test_provider_can_reject_an_assigned_session(make_user, provider):
    session = services.create_session(user=make_user(), provider_id=provider.pk)
    session = services.reject_session(session_id=session.pk, actor=provider.user)
    assert (session.status, session.ended_by, session.end_reason) == (
        Status.CANCELLED,
        "provider",
        "provider_rejected",
    )


def test_wrong_role_is_not_allowed(make_accepted, provider):
    session = make_accepted(balance="500.00")
    with pytest.raises(NotAllowed):
        services.start_session(session_id=session.pk, actor=provider.user)


def test_outsiders_cannot_see_a_session(make_accepted, make_user, make_provider):
    session = make_accepted(balance="500.00")
    for outsider in (make_user("stranger"), make_provider("other-astro").user):
        with pytest.raises(NotFound):
            services.bill_session(session_id=session.pk, actor=outsider)
