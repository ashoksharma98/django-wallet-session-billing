from decimal import Decimal

import pytest
from django.db.models import Sum

from accounts.models import User
from accounts.services import register_user, update_provider_rate
from common.exceptions import InsufficientBalance, NotFound, ValidationFailed
from consultations.models import ConsultationSession
from payments import signing
from payments.models import RechargeTransaction
from payments.services import initiate_recharge, process_callback
from wallet import services as wallet_services
from wallet.models import WalletTransaction

pytestmark = pytest.mark.django_db


# --- Signup ----------------------------------------------------------------------


def test_register_user_creates_wallet_and_token():
    user = register_user(username="u", password="pw-123456", role="USER")
    assert user.wallet.balance == Decimal("0.00")
    assert user.auth_token.key
    assert not hasattr(user, "provider_profile")


def test_register_provider_creates_profile_and_no_wallet():
    user = register_user(
        username="p", password="pw-123456", role="PROVIDER", rate_per_minute=Decimal("50")
    )
    assert user.provider_profile.rate_per_minute == Decimal("50")
    assert not hasattr(user, "wallet")


@pytest.mark.parametrize(
    "kwargs",
    [
        {"role": "PROVIDER"},  # rate required
        {"role": "PROVIDER", "rate_per_minute": Decimal("0")},
        {"role": "USER", "rate_per_minute": Decimal("10")},  # users have no rate
        {"role": "ADMIN"},
    ],
)
def test_register_rejects_invalid_role_data(kwargs):
    with pytest.raises(ValidationFailed):
        register_user(username="x", password="pw-123456", **kwargs)
    assert not User.objects.exists()  # nothing half-created


def test_update_provider_rate(make_provider):
    profile = make_provider(rate="50.00")
    update_provider_rate(profile=profile, rate_per_minute=Decimal("60.00"))
    profile.refresh_from_db()
    assert profile.rate_per_minute == Decimal("60.00")
    with pytest.raises(ValidationFailed):
        update_provider_rate(profile=profile, rate_per_minute=Decimal("0"))


# --- Wallet ----------------------------------------------------------------------


def test_debit_refuses_to_overdraw_and_leaves_everything_unchanged(make_user, make_provider):
    user = make_user(balance="40.00")
    session = ConsultationSession.objects.create(user=user, provider=make_provider())
    with pytest.raises(InsufficientBalance):
        wallet_services.debit(
            user_id=user.pk, amount=Decimal("50.00"), session=session, minute_number=1
        )
    user.wallet.refresh_from_db()
    assert user.wallet.balance == Decimal("40.00")
    assert not WalletTransaction.objects.exists()


# --- Recharge --------------------------------------------------------------------


def balance(user) -> Decimal:
    user.wallet.refresh_from_db()
    return user.wallet.balance


def test_duplicate_success_callback_credits_once(make_user):
    user = make_user()
    recharge = initiate_recharge(wallet=user.wallet, amount=Decimal("500.00"))

    first = process_callback(reference=str(recharge.reference), status="success")
    second = process_callback(reference=str(recharge.reference), status="success")

    assert (first.already_processed, second.already_processed) == (False, True)
    assert balance(user) == Decimal("500.00")
    assert WalletTransaction.objects.filter(recharge=recharge).count() == 1


def test_failed_callback_does_not_credit_and_later_success_is_ignored(make_user):
    user = make_user()
    recharge = initiate_recharge(wallet=user.wallet, amount=Decimal("500.00"))

    process_callback(reference=str(recharge.reference), status="failed")
    late = process_callback(reference=str(recharge.reference), status="success")

    assert late.already_processed
    assert late.recharge.status == RechargeTransaction.Status.FAILED
    assert balance(user) == Decimal("0.00")


@pytest.mark.parametrize("reference", ["8f14e45f-ceea-467a-9575-8f1d2c3b4a5e", "not-a-uuid"])
def test_callback_for_unknown_reference_is_not_found(reference):
    with pytest.raises(NotFound):
        process_callback(reference=reference, status="success")


def test_callback_with_unknown_status_is_rejected(make_user):
    recharge = initiate_recharge(wallet=make_user().wallet, amount=Decimal("10.00"))
    with pytest.raises(ValidationFailed):
        process_callback(reference=str(recharge.reference), status="refunded")


def test_balance_always_equals_the_ledger(make_user):
    user = make_user()
    for amount in ("100.00", "250.50"):
        recharge = initiate_recharge(wallet=user.wallet, amount=Decimal(amount))
        process_callback(reference=str(recharge.reference), status="success")
    ledger = WalletTransaction.objects.filter(wallet=user.wallet).aggregate(s=Sum("amount"))["s"]
    assert balance(user) == ledger == Decimal("350.50")


# --- Signature -------------------------------------------------------------------


def test_signature_accepts_exact_body_and_rejects_anything_else():
    body = b'{"reference": "abc", "status": "success"}'
    signature = signing.sign(body)
    assert signing.is_valid(body, signature)
    assert not signing.is_valid(body + b" ", signature)  # body changed
    assert not signing.is_valid(body, "0" * 64)  # wrong signature
    assert not signing.is_valid(body, None)  # missing


# --- Limits and races (regressions found in QA) ------------------------------------------


def test_credit_that_would_overflow_the_wallet_is_refused_cleanly(make_user):
    from common.exceptions import WalletLimitExceeded
    from wallet.models import Wallet
    from wallet.services import MAX_BALANCE

    user = make_user()
    Wallet.objects.filter(user=user).update(balance=MAX_BALANCE - Decimal("50.00"))
    recharge = initiate_recharge(wallet=user.wallet, amount=Decimal("100.00"))

    with pytest.raises(WalletLimitExceeded):
        process_callback(reference=str(recharge.reference), status="success")

    recharge.refresh_from_db()
    assert recharge.status == RechargeTransaction.Status.PENDING  # rolled back, retry-safe
    assert balance(user) == MAX_BALANCE - Decimal("50.00")


def test_register_with_a_taken_username_is_a_validation_error_not_a_crash(make_user):
    make_user("taken")
    with pytest.raises(ValidationFailed):
        register_user(username="taken", password="pw-123456", role="USER")
