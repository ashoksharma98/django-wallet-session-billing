from decimal import Decimal

from rest_framework import serializers

from wallet.models import Wallet

from . import billing
from .models import ConsultationSession


class SessionSerializer(serializers.ModelSerializer):
    provider = serializers.SerializerMethodField()
    billed_amount = serializers.SerializerMethodField()
    ended_by = serializers.SerializerMethodField()
    end_reason = serializers.SerializerMethodField()
    paid_until = serializers.SerializerMethodField()
    next_minute_affordable = serializers.SerializerMethodField()

    class Meta:
        model = ConsultationSession
        fields = [
            "id",
            "status",
            "user",
            "provider",
            "rate_per_minute",
            "started_at",
            "ended_at",
            "billed_minutes",
            "billed_amount",
            "actual_seconds",
            "ended_by",
            "end_reason",
            "paid_until",
            "next_minute_affordable",
            "created_at",
        ]

    def get_provider(self, session):
        if session.provider is None:
            return None
        return {"id": session.provider.pk, "username": session.provider.user.username}

    def get_billed_amount(self, session) -> str:
        rate = session.rate_per_minute or Decimal("0.00")
        return f"{rate * session.billed_minutes:.2f}"

    def get_ended_by(self, session):
        return session.ended_by or None

    def get_end_reason(self, session):
        return session.end_reason or None

    def get_paid_until(self, session):
        if session.status != ConsultationSession.Status.IN_PROGRESS:
            return None
        paid_until = billing.paid_until(session.started_at, session.billed_minutes)
        return serializers.DateTimeField().to_representation(paid_until)

    def get_next_minute_affordable(self, session):
        """A yes/no for the warning; the user's balance itself is never exposed."""
        if session.status != ConsultationSession.Status.IN_PROGRESS:
            return None
        balance = Wallet.objects.values_list("balance", flat=True).get(user_id=session.user_id)
        return balance >= session.rate_per_minute


DB_ID = {"min_value": 1, "max_value": 2**63 - 1}  # a BigAutoField's range


class CreateSessionSerializer(serializers.Serializer):
    provider_id = serializers.IntegerField(required=False, allow_null=True, **DB_ID)


class AssignSerializer(serializers.Serializer):
    provider_id = serializers.IntegerField(**DB_ID)
