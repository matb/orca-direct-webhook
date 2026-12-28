from __future__ import annotations

import hashlib
import hmac

DEFAULT_PREFIX = "sha256="


def sign(secret: bytes, body: bytes, prefix: str = DEFAULT_PREFIX) -> str:
    return prefix + hmac.new(secret, body, hashlib.sha256).hexdigest()


def verify(secret: bytes, body: bytes, header: str | None, prefix: str = DEFAULT_PREFIX) -> bool:
    """Check ``header`` against ``prefix`` + hex HMAC-SHA256 of ``body``; ``prefix`` may be ""."""
    if not header or not secret:
        return False
    expected = sign(secret, body, prefix)
    return hmac.compare_digest(expected.encode("ascii"), header.strip().encode("ascii", "replace"))
