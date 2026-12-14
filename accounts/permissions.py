"""
Role gates for the API layer: who may call an endpoint at all.

Checks that depend on a specific session (owner, assigned provider, state) live
in the consultation services instead, because they need the locked session row
and must also apply outside HTTP (management command, tests).
"""

from rest_framework.permissions import BasePermission

from .models import User


class _HasRole(BasePermission):
    role: str

    def has_permission(self, request, view) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and user.role == self.role)


class IsUser(_HasRole):
    role = User.Role.USER
    message = "Only users (not providers) can do this."


class IsProvider(_HasRole):
    role = User.Role.PROVIDER
    message = "Only providers can do this."
