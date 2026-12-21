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
import math
import os
import threading
import time
from typing import Any, Callable
from urllib.parse import urlsplit
import uuid

from fastapi import Cookie, Header, HTTPException, Request, Response, status
from starlette.requests import HTTPConnection

from core.r42_database import database_path, sqlite_connection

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
CREATE TABLE IF NOT EXISTS r42_jwt_revocations (
    jti TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    revoked_at REAL NOT NULL,
    expires_at REAL NOT NULL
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
        self.db_path = database_path("R42_AUTH_DB_PATH", db_path)
        self._lock = threading.RLock()
        self._conn = sqlite_connection(self.db_path)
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
        if (
            not all(x.strip() for x in (key_id, tenant_id, actor_id))
            or len(raw_key.strip()) < 12
            or raw_key.strip() != raw_key
        ):
            raise ValueError("Invalid API key record")
        if expires_at is not None and not math.isfinite(expires_at):
            raise ValueError("Invalid expiration time")
        if any(r not in ROLE_HIERARCHY for r in roles):
            raise ValueError("Unrecognized role")
        lookup_hash = self.hash_api_key(raw_key)
        with self._lock, self._conn:
            cursor = self._conn.execute(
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
                WHERE r42_api_keys.tenant_id = excluded.tenant_id
                  AND r42_api_keys.actor_id = excluded.actor_id
                  AND r42_api_keys.revoked = 0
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
            if not cursor.rowcount:
                raise ValueError("API key cannot be reassigned or resurrected")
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
        if expires_at is not None and (
            not math.isfinite(float(expires_at)) or float(expires_at) <= time.time()
        ):
            return None
        try:
            values = json.loads(row["roles_json"])
            if not isinstance(values, list) or any(
                not isinstance(r, str) or r not in ROLE_HIERARCHY for r in values
            ):
                return None
            roles = tuple(values)
        except (ValueError, TypeError):
            return None
        return VerifiedPrincipal(
            actor_id=str(row["actor_id"]),
            tenant_id=str(row["tenant_id"]),
            roles=roles,
            auth_method="api_key",
            token_id=str(row["key_id"]),
        )

    def revoke_token(self, tenant_id: str, jti: str, expires_at: float) -> None:
        if not jti or not tenant_id or not math.isfinite(expires_at) or expires_at <= time.time():
            raise ValueError("Provide a live token ID, expiration and tenant")
        with self._lock, self._conn:
            self._conn.execute(
                "DELETE FROM r42_jwt_revocations WHERE expires_at <= ?", (time.time(),)
            )
            self._conn.execute(
                "INSERT INTO r42_jwt_revocations VALUES (?,?,?,?) ON CONFLICT(jti) DO UPDATE "
                "SET expires_at=max(excluded.expires_at,r42_jwt_revocations.expires_at)",
                (jti, tenant_id, time.time(), expires_at),
            )

    def revoked(self, jti: str) -> bool:
        with self._lock:
            return (
                self._conn.execute(
                    "SELECT 1 FROM r42_jwt_revocations WHERE jti=? AND expires_at>?",
                    (jti, time.time()),
                ).fetchone()
                is not None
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
    raw = os.getenv("R42_AUTH_SECRET")
    if (
        not raw
        or len(raw.strip().encode()) < 32
        or raw.strip() == os.getenv("R42_EVENT_SIGNING_SECRET")
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "AUTH_SECRET_NOT_CONFIGURED",
                "message": "R42_AUTH_SECRET environment variable must be configured (>= 32 bytes).",
            },
            headers=NO_STORE_HEADERS,
        )
    return raw.strip().encode("utf-8")


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    raw = base64.b64decode(data + pad, altchars=b"-_", validate=True)
    if _b64url_encode(raw) != data:
        raise ValueError("Non-canonical JWT segment")
    return raw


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
    payload["jti"] = jti or uuid.uuid4().hex
    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(secret, signing_input, hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{_b64url_encode(sig)}"


def verify_hs256_token(token: str, secret: bytes) -> VerifiedPrincipal | None:
    """Verify HS256 JWT signature (constant-time) and expiration; reject alg:none or tampering."""
    parts = token.split(".")
    if len(parts) != 3 or len(token) > 8192 or len(secret) < 32:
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

    if not isinstance(payload, dict):
        return None
    now = time.time()
    for field in ("exp", "iat", "nbf"):
        value = payload.get(field)
        if value is None and field != "exp":
            continue
        if type(value) not in (int, float) or abs(value) > 10**12 or not math.isfinite(value):
            return None
        if (field == "exp" and value <= now) or (field != "exp" and value > now):
            return None
    actor_id, tenant_id = payload.get("sub"), payload.get("tenant_id")
    if not all(
        isinstance(x, str) and x and x == x.strip() and len(x) <= 255
        for x in (actor_id, tenant_id, payload.get("jti"))
    ):
        return None
    raw_roles = payload.get("roles")
    if not isinstance(raw_roles, list) or any(
        not isinstance(r, str) or r not in ROLE_HIERARCHY for r in raw_roles
    ):
        return None
    roles = tuple(raw_roles)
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

    if sum(v is not None for v in (authorization, api_key)) > 1:
        raise _auth_error(401, "UNAUTHENTICATED", "Use one credential")
    if api_key is not None:
        repo = key_repo or get_api_key_repository()
        principal = repo.lookup_by_raw_key(api_key.strip())
    elif authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        secret = get_validated_auth_secret()
        principal = verify_hs256_token(token, secret)
    elif dt_token and authorization is None:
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

    if (
        principal is not None
        and principal.token_id
        and principal.auth_method != "api_key"
        and (key_repo or get_api_key_repository()).revoked(principal.token_id)
    ):
        principal = None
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


def same_site_origin(request: HTTPConnection) -> bool:
    """Validate the actual browser origin for native cookies and sockets."""
    from deeptutor.api.routers.auth import _request_frontend_host
    from deeptutor.multi_user.session_handoff import HandoffError, canonical_host

    headers = request.headers
    if len(headers.getlist("origin")) != 1 or headers.get("sec-fetch-site") in {
        "cross-site",
        "same-site",
    }:
        return False
    try:
        origin = urlsplit(headers["origin"])
        if origin.scheme not in {"http", "https"} or origin.path or origin.query or origin.fragment:
            return False
        # Next rewrites Host to the API address. Use its original frontend
        # authority only from the same trusted proxy peers as native login.
        if "x-deeptutor-frontend-host" in headers:
            if len(headers.getlist("x-deeptutor-frontend-host")) != 1:
                return False
            host = _request_frontend_host(request)
            if not host:
                return False
        else:
            scheme = "https" if request.scope["scheme"] in {"https", "wss"} else "http"
            if scheme != origin.scheme or len(headers.getlist("host")) != 1:
                return False
            host = headers["host"]
        port = 443 if origin.scheme == "https" else 80
        return canonical_host(origin.netloc, default_port=port) == canonical_host(
            host, default_port=port
        )
    except (ValueError, HandoffError):
        return False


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
        if any(
            len(request.headers.getlist(h)) > 1
            for h in ("authorization", "x-api-key", "x-tenant-id")
        ):
            raise _auth_error(400, "AMBIGUOUS_CREDENTIALS", "Multiple credential headers")
        if dt_token and authorization is None and x_api_key is None:
            if request.scope.get("method") not in ("GET", "HEAD", "OPTIONS"):
                if not same_site_origin(request):
                    raise _auth_error(403, "INVALID_ORIGIN", "Cross-origin session request refused")
            # A native login grants a personal tenant, never an organization
            # selected by a header or an unverified client role.
            from deeptutor.services import auth

            if auth.AUTH_ENABLED:
                from starlette.concurrency import run_in_threadpool

                payload = await run_in_threadpool(auth.decode_token, dt_token)
                if payload is not None and payload.user_id:
                    principal = VerifiedPrincipal(
                        payload.user_id,
                        "personal:" + payload.user_id,
                        ("member",),
                        "session_cookie",
                    )
                    if declared_tenant:
                        enforce_tenant_match(principal, declared_tenant)
                    if not principal.has_any_role(required_roles):
                        raise _auth_error(403, "FORBIDDEN_ROLE", "Insufficient account role")
                    return principal
        return resolve_principal(
            authorization=authorization,
            api_key=x_api_key,
            dt_token=dt_token,
            declared_tenant_header=declared_tenant,
            required_roles=required_roles,
        )

    return _dependency
