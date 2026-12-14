"""
HMAC-SHA256 signatures for the mock recharge callback.

The signature is computed over the raw request bytes, before any JSON parsing:
re-encoding parsed JSON could change the bytes and break verification.
"""

import hashlib
import hmac

from django.conf import settings


def sign(body: bytes) -> str:
    key = settings.RECHARGE_WEBHOOK_SECRET.encode()
    return hmac.new(key, body, hashlib.sha256).hexdigest()


def is_valid(body: bytes, signature: str | None) -> bool:
    if not signature:
        return False
    return hmac.compare_digest(sign(body), signature)  # constant time
