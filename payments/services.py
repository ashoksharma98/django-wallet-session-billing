from dataclasses import dataclass
from decimal import Decimal

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction

from common.exceptions import NotFound, ValidationFailed
from wallet import services as wallet_services
from wallet.models import Wallet

from .models import RechargeTransaction

MAX_RECHARGE_AMOUNT = Decimal("100000.00")


@dataclass(frozen=True)
class CallbackResult:
    recharge: RechargeTransaction
    already_processed: bool


def initiate_recharge(*, wallet: Wallet, amount: Decimal) -> RechargeTransaction:
    """Taking the wallet (not the user) means only wallet owners, i.e. USERs, can recharge."""
    if not 0 < amount <= MAX_RECHARGE_AMOUNT:
        raise ValidationFailed(f"amount must be greater than 0 and at most {MAX_RECHARGE_AMOUNT}.")
    return RechargeTransaction.objects.create(user_id=wallet.user_id, amount=amount)


@transaction.atomic
def process_callback(*, reference: str, status: str) -> CallbackResult:
    """
    Settle a pending recharge. Idempotent: gateways deliver callbacks at least
    once, so a repeat (or a conflicting status after settlement) is a no-op.

    The recharge row is locked first, so two identical callbacks arriving at the
    same moment run one after the other: the second sees it already settled.
    """
    if status not in (RechargeTransaction.Status.SUCCESS, RechargeTransaction.Status.FAILED):
        raise ValidationFailed("status must be 'success' or 'failed'.")

    try:
        recharge = RechargeTransaction.objects.select_for_update().get(reference=reference)
    except (RechargeTransaction.DoesNotExist, DjangoValidationError):  # unknown or malformed
        raise NotFound(f"No recharge with reference '{reference}'.") from None

    if recharge.status != RechargeTransaction.Status.PENDING:
        return CallbackResult(recharge=recharge, already_processed=True)

    recharge.status = status
    recharge.save(update_fields=["status", "updated_at"])
    if status == RechargeTransaction.Status.SUCCESS:
        wallet_services.credit(user_id=recharge.user_id, amount=recharge.amount, recharge=recharge)
    return CallbackResult(recharge=recharge, already_processed=False)
