from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.permissions import IsUser

from . import services
from .serializers import AssignSerializer, CreateSessionSerializer, SessionSerializer


class SessionViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """
    Sessions and their lifecycle actions: one endpoint per transition.

    Only the role gate (who may create) is a DRF permission. Whether the caller
    may act on *this* session, and whether its state allows it, is decided by
    the services under a row lock: outsiders get 404, the wrong party 403, an
    invalid transition 400.
    """

    serializer_class = SessionSerializer
    lookup_value_regex = r"\d+"

    def get_permissions(self):
        if self.action == "create":
            return [IsUser()]
        return [IsAuthenticated()]

    def get_queryset(self):
        return services.sessions_visible_to(self.request.user).select_related("provider__user")

    def create(self, request):
        serializer = CreateSessionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        session = services.create_session(user=request.user, **serializer.validated_data)
        return Response(SessionSerializer(session).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def assign(self, request, pk):
        serializer = AssignSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        session = services.assign_session(
            session_id=int(pk), actor=request.user, **serializer.validated_data
        )
        return Response(SessionSerializer(session).data)

    @action(detail=True, methods=["post"])
    def accept(self, request, pk):
        return self._respond(services.accept_session, pk)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk):
        return self._respond(services.reject_session, pk)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk):
        return self._respond(services.cancel_session, pk)

    @action(detail=True, methods=["post"])
    def start(self, request, pk):
        return self._respond(services.start_session, pk)

    @action(detail=True, methods=["post"])
    def end(self, request, pk):
        return self._respond(services.end_session, pk)

    @action(detail=True, methods=["post"])
    def bill(self, request, pk):
        result = services.bill_session(session_id=int(pk), actor=request.user)
        return Response(
            {
                "minutes_charged": result.minutes_charged,
                "session": SessionSerializer(result.session).data,
            }
        )

    def _respond(self, service, pk):
        session = service(session_id=int(pk), actor=self.request.user)
        return Response(SessionSerializer(session).data)
