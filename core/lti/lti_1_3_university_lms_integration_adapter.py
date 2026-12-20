"""R42-F08: LTI 1.3 University & LMS Integration canonical SQLite adapter (OWN-08)."""

from __future__ import annotations

import sqlite3
import time
from typing import Any
import uuid

from core.r42_prod_runtime import R42DomainError, SQLiteR42FeatureRepository

FEATURE_ID = "R42-F08"
STATE_TABLE = "rj_deeptutor_core_f08_state_f08"
LEDGER_TABLE = "rj_deeptutor_core_f08_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.lti_1_3_university_lms_integration.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/lti-1-3-university-lms-integration"


class LtiUniversityLmsAdapter:
    """Persistent SQLite adapter for LTI 1.3 deployments, nonces, and AGS grade passbacks."""

    def __init__(self, repo: SQLiteR42FeatureRepository | None = None) -> None:
        self.repo = repo or SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
        )
        self._ensure_aux_tables()

    def _ensure_aux_tables(self) -> None:
        with self.repo._lock:
            conn = self.repo._conn
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS r42_f08_used_nonces (
                    tenant_id TEXT NOT NULL,
                    client_id TEXT NOT NULL,
                    nonce_hmac TEXT NOT NULL,
                    used_at REAL NOT NULL,
                    PRIMARY KEY (tenant_id, client_id, nonce_hmac)
                );
                CREATE TABLE IF NOT EXISTS r42_f08_grade_passbacks (
                    passback_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    lineitem_id TEXT NOT NULL,
                    student_sub_sha256 TEXT NOT NULL,
                    score_given REAL NOT NULL,
                    score_maximum REAL NOT NULL,
                    status TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_f08_passbacks_tenant
                    ON r42_f08_grade_passbacks (tenant_id, resource_id, created_at);
                """
            )

    def consume_nonce(self, *, tenant_id: str, client_id: str, nonce_hmac: str) -> None:
        """Atomically record a used OIDC nonce; raise 409 NONCE_REPLAY on replay."""
        now = time.time()
        try:
            with self.repo._lock:
                conn = self.repo._conn
                conn.execute(
                    """
                    INSERT INTO r42_f08_used_nonces (tenant_id, client_id, nonce_hmac, used_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (tenant_id, client_id, nonce_hmac, now),
                )
        except sqlite3.IntegrityError as exc:
            raise R42DomainError(
                409,
                "NONCE_REPLAY",
                "LTI 1.3 OIDC nonce has already been consumed for this tenant and client.",
            ) from exc

    def record_grade_passback(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        lineitem_id: str,
        student_sub_sha256: str,
        score_given: float,
        score_maximum: float,
        status: str,
    ) -> dict[str, Any]:
        passback_id = f"ags_{uuid.uuid4().hex[:16]}"
        now = time.time()
        with self.repo._lock:
            conn = self.repo._conn
            conn.execute(
                """
                INSERT INTO r42_f08_grade_passbacks (
                    passback_id, tenant_id, resource_id, lineitem_id,
                    student_sub_sha256, score_given, score_maximum, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    passback_id,
                    tenant_id,
                    resource_id,
                    lineitem_id,
                    student_sub_sha256,
                    score_given,
                    score_maximum,
                    status,
                    now,
                ),
            )
        return {
            "passback_id": passback_id,
            "tenant_id": tenant_id,
            "resource_id": resource_id,
            "lineitem_id": lineitem_id,
            "student_sub_sha256": student_sub_sha256,
            "score_given": score_given,
            "score_maximum": score_maximum,
            "status": status,
            "created_at": now,
        }

    def list_grade_passbacks(self, *, tenant_id: str, resource_id: str) -> list[dict[str, Any]]:
        with self.repo._lock:
            conn = self.repo._conn
            rows = conn.execute(
                """
                SELECT passback_id, lineitem_id, student_sub_sha256,
                       score_given, score_maximum, status, created_at
                FROM r42_f08_grade_passbacks
                WHERE tenant_id = ? AND resource_id = ?
                ORDER BY created_at DESC
                """,
                (tenant_id, resource_id),
            ).fetchall()
        return [
            {
                "passback_id": str(r["passback_id"]),
                "lineitem_id": str(r["lineitem_id"]),
                "student_sub_sha256": str(r["student_sub_sha256"]),
                "score_given": float(r["score_given"]),
                "score_maximum": float(r["score_maximum"]),
                "status": str(r["status"]),
                "created_at": float(r["created_at"]),
            }
            for r in rows
        ]
