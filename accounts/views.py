from django.db.models import Exists, OuterRef
from rest_framework import generics, status
from rest_framework.authtoken.views import ObtainAuthToken
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from consultations.models import ConsultationSession

from . import services
from .models import ProviderProfile
from .permissions import IsProvider, IsUser
from .serializers import (
    ProviderProfileSerializer,
    ProviderRateSerializer,
    ProviderSerializer,
    RegisteredUserSerializer,
    RegisterSerializer,
)


class RegisterView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = services.register_user(**serializer.validated_data)
        return Response(RegisteredUserSerializer(user).data, status=status.HTTP_201_CREATED)


class LoginView(ObtainAuthToken):
    """Returns {"token": "..."} for valid credentials."""

    authentication_classes = []
    permission_classes = [AllowAny]


class ProviderListView(generics.ListAPIView):
    """Providers and their rates, for a user choosing whom to consult."""

    permission_classes = [IsUser]
    serializer_class = ProviderSerializer

    def get_queryset(self):
        in_session = ConsultationSession.objects.filter(
            provider=OuterRef("pk"), status=ConsultationSession.Status.IN_PROGRESS
        )
        return (
            ProviderProfile.objects.select_related("user")
            .annotate(is_busy=Exists(in_session))  # computed per request, never stored
            .order_by("user__username")
        )


class ProviderMeView(APIView):
    permission_classes = [IsProvider]

    def patch(self, request):
        serializer = ProviderRateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile = services.update_provider_rate(
            profile=request.user.provider_profile, **serializer.validated_data
        )
        return Response(ProviderProfileSerializer(profile).data)
