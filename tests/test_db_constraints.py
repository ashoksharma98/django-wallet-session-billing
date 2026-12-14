"""
The database is the last line of defence for the money and concurrency rules.
These tests bypass all service code and prove each guarantee holds at the
database level on its own.
"""

from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError

from accounts.models import ProviderProfile
from consultations.models import ConsultationSession
from payments.models import RechargeTransaction
from wallet.models import Wallet, WalletTransaction

pytestmark = pytest.mark.django_db

Status = ConsultationSession.Status


def assert_rejected(create):
    """The write must fail with an IntegrityError (inside a savepoint, so the test can continue)."""
    with pytest.raises(IntegrityError), transaction.atomic():
        create()


@pytest.fixture
def user(make_user):
    return make_user(balance="100.00")


@pytest.fixture
def provider(make_provider):
    return make_provider()


@pytest.fixture
def session(user, provider):
    return ConsultationSession.objects.create(user=user, provider=provider)


@pytest.fixture
def recharge(user):
    return RechargeTransaction.objects.create(user=user, amount=Decimal("100.00"))


def debit(session, minute, amount="50.00"):
    return WalletTransaction.objects.create(
        wallet=session.user.wallet,
        type=WalletTransaction.Type.DEBIT,
        amount=Decimal(amount),
        session=session,
        minute_number=minute,
    )


# --- Wallet balance ---------------------------------------------------------


def test_wallet_balance_cannot_go_negative(user):
    Wallet.objects.filter(pk=user.wallet.pk).update(balance=Decimal("0.00"))  # boundary is allowed
    assert_rejected(
        lambda: Wallet.objects.filter(pk=user.wallet.pk).update(balance=Decimal("-0.01"))
    )


# --- Ledger: duplicate protection --------------------------------------------


def test_same_session_minute_cannot_be_debited_twice(session):
    debit(session, minute=1)
    assert_rejected(lambda: debit(session, minute=1))


def test_same_minute_number_is_fine_for_different_sessions(user, session, make_provider):
    other = ConsultationSession.objects.create(user=user, provider=make_provider("astro2"))
    debit(session, minute=1)
    debit(other, minute=1)
    assert WalletTransaction.objects.count() == 2


def test_recharge_can_credit_the_wallet_only_once(user, recharge):
    def credit():
        return WalletTransaction.objects.create(
            wallet=user.wallet,
            type=WalletTransaction.Type.CREDIT,
            amount=recharge.amount,
            recharge=recharge,
        )

    credit()
    assert_rejected(credit)


# --- Ledger: row shape and amounts --------------------------------------------


@pytest.mark.parametrize(
    "fields",
    [
        pytest.param({"type": "debit"}, id="debit-without-session"),
        pytest.param({"type": "debit", "with_session": True}, id="debit-without-minute"),
        pytest.param({"type": "debit", "with_session": True, "minute": 0}, id="debit-minute-zero"),
        pytest.param({"type": "credit"}, id="credit-without-recharge"),
        pytest.param(
            {"type": "credit", "with_recharge": True, "with_session": True, "minute": 1},
            id="credit-tied-to-a-session",
        ),
        pytest.param(
            {"type": "debit", "with_session": True, "minute": 1, "with_recharge": True},
            id="debit-tied-to-a-recharge",
        ),
    ],
)
def test_malformed_ledger_rows_are_rejected(fields, user, session, recharge):
    assert_rejected(
        lambda: WalletTransaction.objects.create(
            wallet=user.wallet,
            type=fields["type"],
            amount=Decimal("50.00"),
            session=session if fields.get("with_session") else None,
            minute_number=fields.get("minute"),
            recharge=recharge if fields.get("with_recharge") else None,
        )
    )


@pytest.mark.parametrize("amount", ["0.00", "-50.00"])
def test_ledger_amount_must_be_positive(session, amount):
    assert_rejected(lambda: debit(session, minute=1, amount=amount))


@pytest.mark.parametrize("amount", ["0.00", "-1.00"])
def test_recharge_amount_must_be_positive(user, amount):
    assert_rejected(lambda: RechargeTransaction.objects.create(user=user, amount=Decimal(amount)))


@pytest.mark.parametrize("rate", ["0.00", "-10.00"])
def test_provider_rate_must_be_positive(provider, rate):
    assert_rejected(
        lambda: ProviderProfile.objects.filter(pk=provider.pk).update(rate_per_minute=Decimal(rate))
    )


# --- One active session per user and per provider ------------------------------


def test_user_cannot_have_two_in_progress_sessions(user, make_provider):
    ConsultationSession.objects.create(
        user=user, provider=make_provider("a1"), status=Status.IN_PROGRESS
    )
    assert_rejected(
        lambda: ConsultationSession.objects.create(
            user=user, provider=make_provider("a2"), status=Status.IN_PROGRESS
        )
    )


def test_provider_cannot_be_in_two_in_progress_sessions(provider, make_user):
    ConsultationSession.objects.create(
        user=make_user("u1"), provider=provider, status=Status.IN_PROGRESS
    )
    assert_rejected(
        lambda: ConsultationSession.objects.create(
            user=make_user("u2"), provider=provider, status=Status.IN_PROGRESS
        )
    )


def test_finished_sessions_do_not_count_as_active(user, provider):
    for status in (Status.COMPLETED, Status.COMPLETED, Status.CANCELLED):
        ConsultationSession.objects.create(user=user, provider=provider, status=status)
    ConsultationSession.objects.create(user=user, provider=provider, status=Status.IN_PROGRESS)
    assert ConsultationSession.objects.filter(status=Status.IN_PROGRESS).count() == 1


# --- Financial history is never cascade-deleted ---------------------------------


def test_session_with_ledger_entries_cannot_be_deleted(session):
    debit(session, minute=1)
    with pytest.raises(ProtectedError):
        session.delete()


def test_user_with_financial_history_cannot_be_deleted(user, recharge):
    with pytest.raises(ProtectedError):
        user.delete()
