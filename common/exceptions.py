"""
Domain errors raised by services, and the single DRF exception handler that
turns every error into the same response shape:

    {"error": {"code": "...", "message": "...", "details": {...}?}}
"""

from django.http import Http404
from rest_framework import exceptions as drf
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler


class DomainError(Exception):
    status_code = 400
    code = "domain_error"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class ValidationFailed(DomainError):
    code = "validation_error"


class InvalidTransition(DomainError):
    code = "invalid_transition"


class InsufficientBalance(DomainError):
    code = "insufficient_balance"


class ActiveSessionExists(DomainError):
    code = "active_session_exists"


class ProviderBusy(DomainError):
    code = "provider_busy"


class NotAllowed(DomainError):
    status_code = 403
    code = "not_allowed"


class InvalidSignature(DomainError):
    status_code = 403
    code = "invalid_signature"


class NotFound(DomainError):
    status_code = 404
    code = "not_found"


def _error(status: int, code: str, message: str, details=None) -> Response:
    body = {"code": code, "message": message}
    if details is not None:
        body["details"] = details
    return Response({"error": body}, status=status)


def handler(exc, context):
    if isinstance(exc, DomainError):
        return _error(exc.status_code, exc.code, exc.message)

    if isinstance(exc, Http404):
        exc = drf.NotFound()

    response = drf_exception_handler(exc, context)
    if response is None:
        return None  # unexpected error: let Django return a 500

    if isinstance(exc, drf.ValidationError):
        return _error(response.status_code, "validation_error", "Invalid input.", response.data)
    if isinstance(exc, drf.NotAuthenticated | drf.AuthenticationFailed):
        code = "not_authenticated"
    elif isinstance(exc, drf.PermissionDenied):
        code = "not_allowed"
    elif isinstance(exc, drf.NotFound):
        code = "not_found"
    else:
        code = exc.default_code if hasattr(exc, "default_code") else "error"

    detail = response.data.get("detail", "") if isinstance(response.data, dict) else ""
    return _error(response.status_code, code, str(detail))
