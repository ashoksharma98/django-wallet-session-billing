from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsUser
from common.exceptions import InvalidSignature

from . import services, signing
from .serializers import CallbackSerializer, RechargeCreateSerializer, RechargeSerializer


class RechargeCreateView(APIView):
    permission_classes = [IsUser]

    def post(self, request):
        serializer = RechargeCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        recharge = services.initiate_recharge(
            wallet=request.user.wallet, amount=serializer.validated_data["amount"]
        )
        return Response(RechargeSerializer(recharge).data, status=status.HTTP_201_CREATED)


class RechargeCallbackView(APIView):
    """
    Called by the (mock) payment gateway, not by a logged-in user: authenticated
    by an HMAC signature of the raw body instead of a token.
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        # Verify the exact bytes received, before DRF parses them.
        if not signing.is_valid(request.body, request.headers.get("X-Signature")):
            raise InvalidSignature("Missing or invalid callback signature.")

        serializer = CallbackSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.process_callback(**serializer.validated_data)
        return Response(
            {
                "reference": str(result.recharge.reference),
                "status": result.recharge.status,
                "already_processed": result.already_processed,
            }
        )
