from django.conf import settings
from django.db import models
from django.db.models import Q


class Wallet(models.Model):
    """A USER's prepaid balance; every change is also recorded in the ledger."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="wallet",
    )
    balance = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(balance__gte=0),
                name="wallet_balance_non_negative",
            ),
        ]

    def __str__(self) -> str:
        return f"Wallet of {self.user.username}: {self.balance}"


class WalletTransaction(models.Model):
    """Append-only ledger: a credit per successful recharge, a debit per billed minute."""

    class Type(models.TextChoices):
        CREDIT = "credit", "Credit"
        DEBIT = "debit", "Debit"

    wallet = models.ForeignKey(Wallet, on_delete=models.PROTECT, related_name="transactions")
    type = models.CharField(max_length=8, choices=Type.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)

    session = models.ForeignKey(
        "consultations.ConsultationSession",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ledger_entries",
    )
    minute_number = models.PositiveIntegerField(null=True, blank=True)

    recharge = models.OneToOneField(
        "payments.RechargeTransaction",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ledger_entry",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=0),
                name="ledger_amount_positive",
            ),
            # isnull=False is required: a CHECK treats `NULL >= 1` as unknown and lets it pass.
            models.CheckConstraint(
                condition=(
                    Q(
                        type="debit",
                        session__isnull=False,
                        minute_number__isnull=False,
                        minute_number__gte=1,
                        recharge__isnull=True,
                    )
                    | Q(
                        type="credit",
                        recharge__isnull=False,
                        session__isnull=True,
                        minute_number__isnull=True,
                    )
                ),
                name="ledger_row_shape",
            ),
            models.UniqueConstraint(
                fields=["session", "minute_number"],
                condition=Q(type="debit"),
                name="one_debit_per_session_minute",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.type} {self.amount} (wallet {self.wallet_id})"
