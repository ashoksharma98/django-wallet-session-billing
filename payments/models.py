import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q


class RechargeTransaction(models.Model):
    """A recharge attempt; the wallet is credited only when a callback settles it as success."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SUCCESS = "success", "Success"
        FAILED = "failed", "Failed"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="recharges",
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reference = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=0),
                name="recharge_amount_positive",
            ),
        ]

    def __str__(self) -> str:
        return f"Recharge {self.reference} ({self.status}, {self.amount})"
