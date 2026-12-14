from decimal import Decimal

from rest_framework import serializers

from .models import RechargeTransaction
from .services import MAX_RECHARGE_AMOUNT


class RechargeCreateSerializer(serializers.Serializer):
    amount = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("0.01"), max_value=MAX_RECHARGE_AMOUNT
    )


class RechargeSerializer(serializers.ModelSerializer):
    class Meta:
        model = RechargeTransaction
        fields = ["reference", "amount", "status"]


class CallbackSerializer(serializers.Serializer):
    reference = serializers.CharField()
    status = serializers.ChoiceField(
        choices=[RechargeTransaction.Status.SUCCESS, RechargeTransaction.Status.FAILED]
    )
