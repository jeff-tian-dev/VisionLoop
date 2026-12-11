"""Generate the Ed25519 key pair for signed license/trial responses.

    python -m server.scripts.generate_signing_key --out RESPONSE_SIGNING.key

Writes the private key (base64url seed) to --out and prints:
  * the RESPONSE_SIGNING_KEY= line for /etc/license-api.env on the server
  * the public key for _PUBLIC_KEY_B64 in app/services/response_signing.py

Keep the private key out of git (*.key is ignored) and back it up: losing it means shipping
a new client with a new public key. Refuses to overwrite an existing file.
"""
from __future__ import annotations

import argparse
import base64
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def b64url_encode(data: bytes) -> str:
    # Same encoding as server.signing; inlined so this runs without the server's dependencies.
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--out", required=True, type=Path, help="file to write the private key to")
    args = ap.parse_args()
    if args.out.exists():
        raise SystemExit(f"{args.out} already exists; not overwriting a signing key.")

    key = Ed25519PrivateKey.generate()
    seed = key.private_bytes(
        serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
    )
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)

    args.out.write_text(f"RESPONSE_SIGNING_KEY={b64url_encode(seed)}\n", encoding="utf-8")
    print(f"Private key written to {args.out} (as an env line for /etc/license-api.env).")
    print(f"Public key for the client: {b64url_encode(public)}")


if __name__ == "__main__":
    main()
