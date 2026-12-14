from decimal import Decimal

from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers
from rest_framework.validators import UniqueValidator

from .models import ProviderProfile, User
from .services import MAX_RATE_PER_MINUTE

RATE = {
    "max_digits": 12,
    "decimal_places": 2,
    "min_value": Decimal("0.01"),
    "max_value": MAX_RATE_PER_MINUTE,
}


class RegisterSerializer(serializers.Serializer):
    username = serializers.CharField(
        max_length=150, validators=[UniqueValidator(queryset=User.objects.all())]
    )
    password = serializers.CharField(write_only=True, validators=[validate_password])
    role = serializers.ChoiceField(choices=User.Role.choices)
    rate_per_minute = serializers.DecimalField(required=False, **RATE)


class RegisteredUserSerializer(serializers.ModelSerializer):
    token = serializers.CharField(source="auth_token.key")

    class Meta:
        model = User
        fields = ["id", "username", "role", "token"]


class ProviderSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(source="pk")
    username = serializers.CharField(source="user.username")
    is_busy = serializers.BooleanField()

    class Meta:
        model = ProviderProfile
        fields = ["id", "username", "rate_per_minute", "is_busy"]


class ProviderRateSerializer(serializers.Serializer):
    rate_per_minute = serializers.DecimalField(**RATE)


class ProviderProfileSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(source="pk")
    username = serializers.CharField(source="user.username")

    class Meta:
        model = ProviderProfile
        fields = ["id", "username", "rate_per_minute"]
