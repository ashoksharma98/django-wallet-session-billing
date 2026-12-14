from django.conf import settings
from django.db import models
from django.db.models import Q


class ConsultationSession(models.Model):
    """A paid 1:1 consultation between a USER and a provider."""

    class Status(models.TextChoices):
        UNASSIGNED = "unassigned", "Unassigned"
        ASSIGNED = "assigned", "Assigned"
        ACCEPTED_BY_PROVIDER = "accepted_by_provider", "Accepted by provider"
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    class EndedBy(models.TextChoices):
        USER = "user", "User"
        PROVIDER = "provider", "Provider"
        SYSTEM = "system", "System"

    class EndReason(models.TextChoices):
        USER_CANCELLED = "user_cancelled", "Cancelled by user"
        PROVIDER_REJECTED = "provider_rejected", "Rejected by provider"
        USER_ENDED = "user_ended", "Ended by user"
        PROVIDER_ENDED = "provider_ended", "Ended by provider"
        INSUFFICIENT_BALANCE = "insufficient_balance", "Insufficient balance"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="consultation_sessions",
    )
    provider = models.ForeignKey(
        "accounts.ProviderProfile",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="consultation_sessions",
    )
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.UNASSIGNED)

    # Copied from the provider's profile at start, then fixed for the session.
    rate_per_minute = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)

    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    billed_minutes = models.PositiveIntegerField(default=0)
    actual_seconds = models.PositiveIntegerField(null=True, blank=True)

    ended_by = models.CharField(max_length=16, choices=EndedBy.choices, blank=True)
    end_reason = models.CharField(max_length=32, choices=EndReason.choices, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user"],
                condition=Q(status="in_progress"),
                name="one_active_session_per_user",
            ),
            models.UniqueConstraint(
                fields=["provider"],
                condition=Q(status="in_progress"),
                name="one_active_session_per_provider",
            ),
        ]

    def __str__(self) -> str:
        return f"Session {self.pk} ({self.status})"
