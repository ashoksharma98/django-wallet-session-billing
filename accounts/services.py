from decimal import Decimal

from django.db import IntegrityError, transaction
from rest_framework.authtoken.models import Token

from common.exceptions import ValidationFailed
from wallet.models import Wallet

from .models import ProviderProfile, User

MAX_RATE_PER_MINUTE = Decimal("10000.00")


@transaction.atomic
def register_user(
    *, username: str, password: str, role: str, rate_per_minute: Decimal | None = None
) -> User:
    """
    Create the account together with its role data and an auth token, in one
    transaction: a USER gets a wallet, a PROVIDER gets a profile with a rate.
    """
    if role == User.Role.PROVIDER:
        if rate_per_minute is None:
            raise ValidationFailed("rate_per_minute is required for providers.")
        _validate_rate(rate_per_minute)
    elif role == User.Role.USER:
        if rate_per_minute is not None:
            raise ValidationFailed("rate_per_minute is only allowed for providers.")
    else:
        raise ValidationFailed(f"Unknown role '{role}'.")

    try:
        with transaction.atomic():
            user = User.objects.create_user(username=username, password=password, role=role)
    except IntegrityError:
        # Two signups with the same name at once: the serializer's uniqueness
        # check can't see the other insert; the unique index catches it.
        raise ValidationFailed("A user with that username already exists.") from None
    if role == User.Role.PROVIDER:
        ProviderProfile.objects.create(user=user, rate_per_minute=rate_per_minute)
    else:
        Wallet.objects.create(user=user)
    Token.objects.create(user=user)
    return user


def update_provider_rate(*, profile: ProviderProfile, rate_per_minute: Decimal) -> ProviderProfile:
    """Affects future sessions only: a running session keeps the rate copied at its start."""
    _validate_rate(rate_per_minute)
    profile.rate_per_minute = rate_per_minute
    profile.save(update_fields=["rate_per_minute"])
    return profile


def _validate_rate(rate: Decimal) -> None:
    if not 0 < rate <= MAX_RATE_PER_MINUTE:
        raise ValidationFailed(
            f"rate_per_minute must be greater than 0 and at most {MAX_RATE_PER_MINUTE}."
        )
