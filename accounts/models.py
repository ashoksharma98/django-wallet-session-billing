from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q


class User(AbstractUser):
    """Custom user with a fixed role (USER or PROVIDER), set once at signup."""

    class Role(models.TextChoices):
        USER = "USER", "User"
        PROVIDER = "PROVIDER", "Provider"

    role = models.CharField(max_length=16, choices=Role.choices)


class ProviderProfile(models.Model):
    """Exists only for PROVIDER accounts."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="provider_profile",
    )
    rate_per_minute = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(rate_per_minute__gt=0),
                name="provider_rate_positive",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user.username} @ {self.rate_per_minute}/min"
