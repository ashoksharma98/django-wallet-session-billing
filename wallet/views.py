from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsUser

from .models import Wallet


class WalletView(APIView):
    permission_classes = [IsUser]

    def get(self, request):
        wallet = Wallet.objects.get(user=request.user)
        return Response({"balance": f"{wallet.balance:.2f}"})
