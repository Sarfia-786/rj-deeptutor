"""Centralized fail-closed server-side auth, tenant isolation, and RBAC guard for R42 v2 routes.

Security invariants:
- NEVER trusts raw spoofable identity/role headers (x-tenant-id, x-actor-id,
  x-actor-roles, x-actor-permissions) to grant authentication or roles.
- Extracts credentials strictly from:
    1) Authorization: Bearer <signed-jwt> (verified via DeepTutor decode_token or
       HMAC-SHA256 using validated R42_AUTH_SECRET env var)
    2) X-API-Key: <raw-key> (SHA-256 lookup_hash verified against real SQLite table r42_api_keys)
    3) dt_token cookie (verified JWT)
- Returns 401 UNAUTHENTICATED on missing, invalid, expired, or spoofed-only credentials.
- Returns 403 TENANT_HEADER_MISMATCH if x-tenant-id is provided and disagrees with verified tenant.
- Returns 403 TENANT_MISMATCH on cross-tenant resource access.
- Returns 403 FORBIDDEN_ROLE on empty roles or insufficient role tier.
- Attaches Cache-Control: no-store to all error and guarded JSON responses.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
import sqlite3
import threading
import time
from typing import Any, Callable

from fastapi import Cookie, Header, HTTPException, Request, Response, status

NO_STORE_HEADERS = {"Cache-Control": "no-store"}
ROLE_HIERARCHY: dict[str, int] = {
    "viewer": 10,
    "member": 20,
    "tutor": 30,
    "editor": 40,
    "admin": 80,
    "owner": 100,
}

_API_KEY_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS r42_api_keys (
    key_id TEXT PRIMARY KEY,
    lookup_hash TEXT NOT NULL UNIQUE,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    roles_json TEXT NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    expires_at REAL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_r42_api_keys_tenant ON r42_api_keys (tenant_id, revoked);
"""


@dataclass(frozen=True)
class VerifiedPrincipal:
    """Server-verified authenticated principal bound to a single tenant."""

    actor_id: str
    tenant_id: str
    roles: tuple[str, ...]
    auth_method: str  # "bearer_jwt" | "api_key" | "session_cookie"
    token_id: str | None = None

    def has_any_role(self, required: tuple[str, ...]) -> bool:
        if not self.roles:
            return False
        if not required:
            return True
        user_max = max((ROLE_HIERARCHY.get(r.lower(), 0) for r in self.roles), default=0)
        req_min = min((ROLE_HIERARCHY.get(r.lower(), 1000) for r in required), default=1000)
        if any(r.lower() in {x.lower() for x in self.roles} for r in required):
            return True
        return user_max >= req_min and user_max > 0


class SQLiteApiKeyRepository:
    """Real SQLite repository for SHA-256 hashed API keys (zero volatile dict runtime store)."""

    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or os.getenv("R42_AUTH_DB_PATH", ":memory:")
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(_API_KEY_SCHEMA_SQL)
            self._conn.commit()

    @staticmethod
    def hash_api_key(raw_key: str) -> str:
        return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()

    def register_key(
        self,
        *,
        key_id: str,
        raw_key: str,
        tenant_id: str,
        actor_id: str,
        roles: tuple[str, ...],
        expires_at: float | None = None,
    ) -> str:
        lookup_hash = self.hash_api_key(raw_key)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO r42_api_keys (
                    key_id, lookup_hash, tenant_id, actor_id, roles_json, revoked, expires_at, created_at
                ) VALUES (?, ?, ?, ?, ?, 0, ?, ?)
                ON CONFLICT(key_id) DO UPDATE SET
                    lookup_hash=excluded.lookup_hash,
                    tenant_id=excluded.tenant_id,
                    actor_id=excluded.actor_id,
                    roles_json=excluded.roles_json,
                    revoked=0,
                    expires_at=excluded.expires_at
                """,
                (
                    key_id,
                    lookup_hash,
                    tenant_id,
                    actor_id,
                    json.dumps(list(roles)),
                    expires_at,
                    time.time(),
                ),
            )
            self._conn.commit()
        return lookup_hash

    def revoke_key(self, key_id: str, tenant_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE r42_api_keys SET revoked = 1 WHERE key_id = ? AND tenant_id = ?",
                (key_id, tenant_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def lookup_by_raw_key(self, raw_key: str) -> VerifiedPrincipal | None:
        if not raw_key or len(raw_key) < 12:
            return None
        lookup_hash = self.hash_api_key(raw_key)
        with self._lock:
            row = self._conn.execute(
                """
                SELECT key_id, tenant_id, actor_id, roles_json, revoked, expires_at
                FROM r42_api_keys
                WHERE lookup_hash = ?
                """,
                (lookup_hash,),
            ).fetchone()
        if row is None:
            return None
        if int(row["revoked"]) != 0:
            return None
        expires_at = row["expires_at"]
        if expires_at is not None and float(expires_at) < time.time():
            return None
        roles = tuple(str(r) for r in json.loads(row["roles_json"]))
        return VerifiedPrincipal(
            actor_id=str(row["actor_id"]),
            tenant_id=str(row["tenant_id"]),
            roles=roles,
            auth_method="api_key",
            token_id=str(row["key_id"]),
        )

    def close(self) -> None:
        with self._lock:
            self._conn.close()


_DEFAULT_REPO_LOCK = threading.RLock()
_DEFAULT_KEY_REPO: SQLiteApiKeyRepository | None = None


def get_api_key_repository() -> SQLiteApiKeyRepository:
    global _DEFAULT_KEY_REPO
    with _DEFAULT_REPO_LOCK:
        if _DEFAULT_KEY_REPO is None:
            _DEFAULT_KEY_REPO = SQLiteApiKeyRepository()
        return _DEFAULT_KEY_REPO


def set_api_key_repository(repo: SQLiteApiKeyRepository | None) -> None:
    global _DEFAULT_KEY_REPO
    with _DEFAULT_REPO_LOCK:
        _DEFAULT_KEY_REPO = repo


def get_validated_auth_secret() -> bytes:
    """Resolve HMAC signing secret strictly from validated environment configuration."""
    raw = os.getenv("R42_AUTH_SECRET") or os.getenv("DEEPTUTOR_AUTH_SECRET")
    if not raw or len(raw.strip()) < 16:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "AUTH_SECRET_NOT_CONFIGURED",
                "message": "R42_AUTH_SECRET environment variable must be configured (>= 16 chars).",
            },
            headers=NO_STORE_HEADERS,
        )
    return raw.strip().encode("utf-8")


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def mint_hs256_token(
    *,
    actor_id: str,
    tenant_id: str,
    roles: tuple[str, ...],
    secret: bytes,
    ttl_seconds: int = 3600,
    jti: str | None = None,
) -> str:
    """Mint a signed HS256 JWT token using standard HMAC-SHA256."""
    header = {"alg": "HS256", "typ": "JWT"}
    now = int(time.time())
    payload: dict[str, Any] = {
        "sub": actor_id,
        "tenant_id": tenant_id,
        "roles": list(roles),
        "iat": now,
        "exp": now + ttl_seconds,
    }
    if jti:
        payload["jti"] = jti
    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(secret, signing_input, hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{_b64url_encode(sig)}"


def verify_hs256_token(token: str, secret: bytes) -> VerifiedPrincipal | None:
    """Verify HS256 JWT signature (constant-time) and expiration; reject alg:none or tampering."""
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
        if header.get("alg") != "HS256":
            return None
        signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
        expected_sig = hmac.new(secret, signing_input, hashlib.sha256).digest()
        actual_sig = _b64url_decode(parts[2])
        if not hmac.compare_digest(expected_sig, actual_sig):
            return None
        payload = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    except Exception:
        return None

    now = time.time()
    exp = payload.get("exp")
    if exp is None or float(exp) < now:
        return None
    nbf = payload.get("nbf")
    if nbf is not None and float(nbf) > now:
        return None
    actor_id = str(payload.get("sub") or "").strip()
    tenant_id = str(payload.get("tenant_id") or "").strip()
    raw_roles = payload.get("roles")
    if not actor_id or not tenant_id or not isinstance(raw_roles, list):
        return None
    roles = tuple(str(r).strip() for r in raw_roles if str(r).strip())
    return VerifiedPrincipal(
        actor_id=actor_id,
        tenant_id=tenant_id,
        roles=roles,
        auth_method="bearer_jwt",
        token_id=str(payload["jti"]) if payload.get("jti") else None,
    )


def _auth_error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"code": code, "message": message},
        headers=NO_STORE_HEADERS,
    )


def enforce_tenant_match(principal: VerifiedPrincipal, target_tenant_id: str) -> None:
    """Fail-closed 403 TENANT_MISMATCH if verified principal attempts cross-tenant access."""
    if principal.tenant_id != target_tenant_id:
        raise _auth_error(
            status.HTTP_403_FORBIDDEN,
            "TENANT_MISMATCH",
            f"Principal tenant '{principal.tenant_id}' cannot access tenant '{target_tenant_id}'.",
        )


def resolve_principal(
    *,
    authorization: str | None,
    api_key: str | None,
    dt_token: str | None,
    declared_tenant_header: str | None,
    required_roles: tuple[str, ...] = (),
    key_repo: SQLiteApiKeyRepository | None = None,
) -> VerifiedPrincipal:
    """Fail-closed server-side credential resolver."""
    principal: VerifiedPrincipal | None = None

    if api_key:
        repo = key_repo or get_api_key_repository()
        principal = repo.lookup_by_raw_key(api_key.strip())
    elif authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        secret = get_validated_auth_secret()
        principal = verify_hs256_token(token, secret)
    elif dt_token:
        secret = get_validated_auth_secret()
        verified = verify_hs256_token(dt_token.strip(), secret)
        if verified is not None:
            principal = VerifiedPrincipal(
                actor_id=verified.actor_id,
                tenant_id=verified.tenant_id,
                roles=verified.roles,
                auth_method="session_cookie",
                token_id=verified.token_id,
            )

    if principal is None:
        raise _auth_error(
            status.HTTP_401_UNAUTHORIZED,
            "UNAUTHENTICATED",
            "Valid Bearer JWT, X-API-Key, or verified session cookie is required.",
        )

    if declared_tenant_header and declared_tenant_header.strip() != principal.tenant_id:
        raise _auth_error(
            status.HTTP_403_FORBIDDEN,
            "TENANT_HEADER_MISMATCH",
            "Declared tenant header does not match authenticated principal tenant.",
        )

    if not principal.roles or not principal.has_any_role(required_roles):
        raise _auth_error(
            status.HTTP_403_FORBIDDEN,
            "FORBIDDEN_ROLE",
            "Authenticated principal lacks required role privileges.",
        )

    return principal


def require_r42_principal(
    required_roles: tuple[str, ...] = ("viewer",),
) -> Callable[..., VerifiedPrincipal]:
    """FastAPI dependency factory enforcing fail-closed auth, tenant isolation, RBAC, and no-store."""

    async def _dependency(
        request: Request,
        response: Response,
        authorization: str | None = Header(default=None, alias="Authorization"),
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        dt_token: str | None = Cookie(default=None, alias="dt_token"),
    ) -> VerifiedPrincipal:
        response.headers["Cache-Control"] = "no-store"
        declared_tenant = request.headers.get("x-tenant-id")
        return resolve_principal(
            authorization=authorization,
            api_key=x_api_key,
            dt_token=dt_token,
            declared_tenant_header=declared_tenant,
            required_roles=required_roles,
        )

    return _dependency
