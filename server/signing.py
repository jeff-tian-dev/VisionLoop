"""Ed25519 signatures on license and trial responses.

The desktop client sends a random ``nonce``; the server answers with its usual JSON plus
``signed`` (base64url of a canonical JSON envelope holding the nonce, the caller's fingerprint
and the response body) and ``sig`` (base64url Ed25519 signature over those exact bytes). The
client verifies with an embedded public key and reads the body only from the envelope, so a
fake server or an edited response can't unlock it, and an old response can't be replayed.

Old clients send no nonce and ignore the extra fields, so they keep working unchanged.

Key: RESPONSE_SIGNING_KEY in /etc/license-api.env, base64url of the 32-byte Ed25519 seed.
Generate a pair with ``python -m server.scripts.generate_signing_key``.
"""
from __future__ import annotations

import base64
import json
import logging
import re
from functools import lru_cache
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .settings import get_settings

logger = logging.getLogger(__name__)

ENVELOPE_VERSION = 1
NONCE_RE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


@lru_cache(maxsize=1)
def _private_key() -> Ed25519PrivateKey | None:
    raw = get_settings().response_signing_key.strip()
    if not raw:
        return None
    return Ed25519PrivateKey.from_private_bytes(b64url_decode(raw))


def check_signing_key() -> None:
    """Call at startup: raises on a malformed key, warns when none is set."""
    if _private_key() is None:
        logger.warning(
            "RESPONSE_SIGNING_KEY is not set: responses go out unsigned and current "
            "desktop clients will refuse them."
        )


def attach_signature(
    out: dict[str, Any],
    *,
    endpoint: str,
    nonce: str | None,
    machine_fingerprint: str,
    license_key: str | None = None,
) -> dict[str, Any]:
    """Return ``out`` plus ``signed``/``sig`` when the caller sent a nonce; else ``out`` as is."""
    if not nonce:
        return out
    key = _private_key()
    if key is None:
        return out
    envelope: dict[str, Any] = {
        "v": ENVELOPE_VERSION,
        "endpoint": endpoint,
        "nonce": nonce,
        "machine_fingerprint": machine_fingerprint,
        "body": out,
    }
    if license_key is not None:
        envelope["license_key"] = license_key
    payload = json.dumps(envelope, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return {**out, "signed": b64url_encode(payload), "sig": b64url_encode(key.sign(payload))}
