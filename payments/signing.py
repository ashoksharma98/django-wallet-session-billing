"""
HMAC-SHA256 signatures for the mock recharge callback.

The signature is computed over the raw request bytes, before any JSON parsing:
re-encoding parsed JSON could change the bytes and break verification.
"""

import hashlib
import hmac
import re

from django.conf import settings

_HEX_SHA256 = re.compile(r"[0-9a-f]{64}")


def sign(body: bytes) -> str:
    key = settings.RECHARGE_WEBHOOK_SECRET.encode()
    return hmac.new(key, body, hashlib.sha256).hexdigest()


def is_valid(body: bytes, signature: str | None) -> bool:
    # Anything that isn't a lowercase hex SHA-256 digest is rejected up front, so
    # arbitrary header values (e.g. non-ASCII) never reach compare_digest.
    if not signature or not _HEX_SHA256.fullmatch(signature):
        return False
    return hmac.compare_digest(sign(body).encode(), signature.encode())  # constant time
