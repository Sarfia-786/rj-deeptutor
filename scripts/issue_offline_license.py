"""Issue an account-bound RJ DeepTutor license on the issuer's machine."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key
import jwt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    keys = parser.add_mutually_exclusive_group(required=True)
    keys.add_argument("--private-key", type=Path, help="Issuer's Ed25519 PEM private key")
    keys.add_argument("--hmac-key", type=Path, help="Dedicated raw secret for a managed server")
    parser.add_argument("--user-id", required=True, help="user_id from GET /api/billing/me")
    parser.add_argument("--tier", required=True, choices=("pro", "team"))
    parser.add_argument("--seats", required=True, type=int)
    term = parser.add_mutually_exclusive_group(required=True)
    term.add_argument("--expires-at", help="Expiration timestamp with timezone")
    term.add_argument("--lifetime", action="store_true")
    args = parser.parse_args()
    if not args.user_id.strip() or args.seats < 1:
        parser.error("Provide a nonempty user ID and a positive seat count.")

    claims = {
        "iss": "rj-deeptutor-licensing",
        "aud": "rj-deeptutor-offline-license",
        "sub": args.user_id,
        "tier": args.tier,
        "seat_limit": args.seats,
        "term": "lifetime" if args.lifetime else "annual",
    }
    try:
        if args.expires_at is not None:
            expiry = datetime.fromisoformat(args.expires_at)
            if expiry.tzinfo is None or expiry <= datetime.now(timezone.utc):
                parser.error("Expiration must be a future timestamp with timezone.")
            claims["exp"] = int(expiry.timestamp())
        if args.private_key:
            key = load_pem_private_key(args.private_key.read_bytes(), password=None)
            if not isinstance(key, Ed25519PrivateKey):
                parser.error("Expected an Ed25519 private key.")
            algorithm = "EdDSA"
        else:
            key = args.hmac_key.read_bytes()
            if len(key) != 32:
                parser.error("Expected a dedicated HMAC secret of exactly 32 bytes.")
            algorithm = "HS256"
        print(jwt.encode(claims, key, algorithm=algorithm))
    except (OSError, ValueError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
