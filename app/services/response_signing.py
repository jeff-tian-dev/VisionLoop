"""Verify Ed25519-signed responses from the license server (see server/signing.py).

Each request carries a fresh random nonce. The server answers with ``signed`` (base64url of a
JSON envelope: nonce, fingerprint, license key, response body) and ``sig``. Only the body
inside a verified envelope is trusted, so a fake server, an edited response or a replayed old
one is rejected with :class:`UnverifiedResponseError`.
"""
from __future__ import annotations

import base64
import binascii
import json
import secrets
from functools import lru_cache
from typing import Any, Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

# Public half of RESPONSE_SIGNING_KEY on the server (server/scripts/generate_signing_key.py).
_PUBLIC_KEY_B64 = "-5frWxpGVOZeQFN0gbZkzGqopBbCf_nuOkt_3PL3Rd8"
_ENVELOPE_VERSION = 1


class UnverifiedResponseError(Exception):
    """The response was unsigned, tampered with, or not an answer to this request."""


def new_nonce() -> str:
    return secrets.token_urlsafe(24)


def _b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


@lru_cache(maxsize=1)
def _public_key() -> Ed25519PublicKey:
    return Ed25519PublicKey.from_public_bytes(_b64url_decode(_PUBLIC_KEY_B64))


def verified_body(
    data: Any,
    *,
    endpoint: str,
    nonce: str,
    machine_fingerprint: str,
    license_key: Optional[str] = None,
) -> dict[str, Any]:
    """Return the signed response body, or raise :class:`UnverifiedResponseError`."""
    if not isinstance(data, dict):
        raise UnverifiedResponseError("response is not a JSON object")
    signed, sig = data.get("signed"), data.get("sig")
    if not isinstance(signed, str) or not isinstance(sig, str):
        raise UnverifiedResponseError("response is not signed")
    try:
        payload = _b64url_decode(signed)
        _public_key().verify(_b64url_decode(sig), payload)
        envelope = json.loads(payload)
    except (InvalidSignature, binascii.Error, ValueError) as exc:
        raise UnverifiedResponseError(f"bad signature: {exc!r}") from None

    expected = {
        "v": _ENVELOPE_VERSION,
        "endpoint": endpoint,
        "nonce": nonce,
        "machine_fingerprint": machine_fingerprint,
    }
    if license_key is not None:
        expected["license_key"] = license_key
    if not isinstance(envelope, dict):
        raise UnverifiedResponseError("signed envelope is not an object")
    for field, value in expected.items():
        if envelope.get(field) != value:
            raise UnverifiedResponseError(f"signed {field} does not match this request")
    body = envelope.get("body")
    if not isinstance(body, dict):
        raise UnverifiedResponseError("signed body missing")
    return body
