"""Verify account-bound offline licenses with the operator's trusted key."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import os
from pathlib import Path

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key
import jwt

from deeptutor.multi_user import paths

ISSUER = "rj-deeptutor-licensing"
AUDIENCE = "rj-deeptutor-offline-license"


class LicenseConfigurationError(RuntimeError):
    """The installation has no usable license verification key."""


@dataclass(frozen=True)
class LicenseGrant:
    tier: str
    seat_limit: int
    expires_at: str | None


def _verification_key() -> tuple[str, Ed25519PublicKey | bytes]:
    public_file = os.getenv("DEEPTUTOR_LICENSE_PUBLIC_KEY_FILE")
    hmac_file = os.getenv("DEEPTUTOR_LICENSE_HMAC_KEY_FILE")
    if public_file and hmac_file:
        raise LicenseConfigurationError("Configure a single license verification key.")

    try:
        if hmac_file:
            secret = Path(hmac_file).read_bytes()
            if len(secret) != 32:
                raise LicenseConfigurationError(
                    "Expected a dedicated HMAC secret of exactly 32 bytes."
                )
            return "HS256", secret

        path = Path(public_file) if public_file else paths.SYSTEM_ROOT / "license-public.pem"
        key = load_pem_public_key(path.read_bytes())
        if not isinstance(key, Ed25519PublicKey):
            raise LicenseConfigurationError("Expected an Ed25519 public key.")
        return "EdDSA", key
    except (OSError, ValueError, UnsupportedAlgorithm) as exc:
        raise LicenseConfigurationError("Cannot load the license verification key.") from exc


def verify_license(token: str, user_id: str) -> LicenseGrant:
    """Validate a signed license before any plan is written."""
    if not 0 < len(token) <= 8192:
        raise jwt.InvalidTokenError("Invalid license length.")
    algorithm, key = _verification_key()
    try:
        claims = jwt.decode(
            token,
            key,
            algorithms=[algorithm],
            issuer=ISSUER,
            audience=AUDIENCE,
            subject=user_id,
            options={
                "require": ["iss", "aud", "sub", "tier", "seat_limit", "term"],
                "strict_aud": True,
            },
        )
    except (TypeError, ValueError, OverflowError, RecursionError) as exc:
        raise jwt.InvalidTokenError("Malformed license claims.") from exc

    tier, seats = claims["tier"], claims["seat_limit"]
    if tier not in ("pro", "team") or type(seats) is not int or seats < 1:
        raise jwt.InvalidTokenError("Invalid license tier or seat limit.")

    if claims["term"] == "lifetime" and "exp" not in claims:
        return LicenseGrant(tier, seats, None)
    if claims["term"] != "annual" or type(claims.get("exp")) is not int:
        raise jwt.InvalidTokenError("Invalid license term or expiration.")
    try:
        expires_at = datetime.fromtimestamp(claims["exp"], timezone.utc).isoformat()
    except (ValueError, OSError, OverflowError) as exc:
        raise jwt.InvalidTokenError("Invalid license expiration.") from exc
    return LicenseGrant(tier, seats, expires_at)
