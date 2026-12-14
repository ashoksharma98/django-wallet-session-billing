"""
The only code that changes a wallet balance.

Each call locks the wallet row and writes the matching ledger entry in the
same transaction. Callers always reach these functions last, so the wallet is
always the last row locked in any transaction (no lock-order cycles).
"""

from decimal import Decimal

from django.db import transaction

from common.exceptions import InsufficientBalance, WalletLimitExceeded

from .models import Wallet, WalletTransaction

# The largest value Wallet.balance (DecimalField(12, 2)) can store.
MAX_BALANCE = Decimal("9999999999.99")


def _require_positive(amount: Decimal) -> None:
    if amount <= 0:
        raise ValueError(f"Amount must be positive, got {amount}.")


@transaction.atomic
def credit(*, user_id: int, amount: Decimal, recharge) -> WalletTransaction:
    _require_positive(amount)
    wallet = Wallet.objects.select_for_update().get(user_id=user_id)
    if wallet.balance + amount > MAX_BALANCE:
        raise WalletLimitExceeded(
            f"Crediting {amount} would exceed the wallet limit of {MAX_BALANCE}."
        )
    wallet.balance += amount
    wallet.save(update_fields=["balance", "updated_at"])
    return WalletTransaction.objects.create(
        wallet=wallet,
        type=WalletTransaction.Type.CREDIT,
        amount=amount,
        recharge=recharge,
    )


@transaction.atomic
def debit(*, user_id: int, amount: Decimal, session, minute_number: int) -> WalletTransaction:
    """Charge one session minute. Raises InsufficientBalance; never lets the balance go negative."""
    _require_positive(amount)
    wallet = Wallet.objects.select_for_update().get(user_id=user_id)
    if wallet.balance < amount:
        raise InsufficientBalance(
            f"Balance {wallet.balance} cannot cover minute {minute_number} at {amount}."
        )
    wallet.balance -= amount
    wallet.save(update_fields=["balance", "updated_at"])
    return WalletTransaction.objects.create(
        wallet=wallet,
        type=WalletTransaction.Type.DEBIT,
        amount=amount,
        session=session,
        minute_number=minute_number,
    )
