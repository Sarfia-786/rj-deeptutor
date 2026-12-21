"""Layer 2 canonical adapter for R42-F77 (Self-Improving Curriculum & Exam Generator)."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterator
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from typing import Any
import uuid

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    R42DomainError,
    SQLiteR42FeatureRepository,
    StoredResource,
)

FEATURE_ID = "R42-F77"
STATE_TABLE = "r42_f77_exam_generator_state"
LEDGER_TABLE = "r42_f77_usage_ledger"
DOMAIN_TABLE = "r42_f77_exam_variants"
SOURCE_URI = "/r42/f77/exam-generator"
EXAM_SLA_MS = 60000.0

_EPHEMERAL_SEED_KEY = secrets.token_bytes(32)


def _check_dag_acyclic(edges: list[ConceptEdgeInput]) -> list[str]:
    """Kahn's topological sort; raises 400 CONCEPT_DAG_CYCLE if a cycle exists."""
    nodes: set[str] = set()
    adj: dict[str, list[str]] = {}
    indeg: dict[str, int] = {}
    for edge in edges:
        src = edge.prerequisite.strip()
        dst = edge.concept.strip()
        nodes.add(src)
        nodes.add(dst)
        adj.setdefault(src, []).append(dst)
        indeg.setdefault(src, 0)
        indeg[dst] = indeg.get(dst, 0) + 1

    queue: deque[str] = deque(sorted(n for n in nodes if indeg.get(n, 0) == 0))
    order: list[str] = []
    while queue:
        cur = queue.popleft()
        order.append(cur)
        for nxt in adj.get(cur, []):
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                queue.append(nxt)

    if len(order) != len(nodes):
        raise R42DomainError(
            status_code=400,
            code="CONCEPT_DAG_CYCLE",
            message="Concept prerequisite graph contains a cycle",
        )
    return order


def _derive_variant_seed(tenant_id: str, student_key: str, concept: str) -> str:
    env_key = os.environ.get("R42_EXAM_SEED_SECRET")
    key = env_key.encode("utf-8") if env_key else _EPHEMERAL_SEED_KEY
    return hmac.new(
        key,
        f"{tenant_id}:{student_key}:{concept}".encode(),
        hashlib.sha256,
    ).hexdigest()


class ConceptEdgeInput(BaseModel):
    prerequisite: str = Field(min_length=1, max_length=100)
    concept: str = Field(min_length=1, max_length=100)


class ExamGeneratorCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    course_code: str = Field(default="MATH-201", min_length=2, max_length=32)
    anti_cheat_variants_enabled: bool = True


class ExamGeneratorUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    course_code: str | None = Field(default=None, min_length=2, max_length=32)
    anti_cheat_variants_enabled: bool | None = None
    status: str | None = None


class ExamGeneratorResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload: dict[str, Any]
    payload_sha256: str
    created_at: float
    updated_at: float


class GenerateExamsRequest(BaseModel):
    concept_edges: list[ConceptEdgeInput] = Field(min_length=1, max_length=200)
    student_keys: list[str] = Field(min_length=1, max_length=100)
    coeff_a: int = Field(default=1, ge=-100, le=100)
    coeff_b: int = Field(default=2, ge=-100, le=100)
    coeff_c: int = Field(default=1, ge=-100, le=100)


class GenerateExamsResponse(BaseModel):
    resource_id: str
    topological_order: list[str]
    variants_generated: int
    solvable_pct: float
    variants: list[dict[str, Any]]
    latency_ms: float
    sla_met: bool


def _to_response(res: StoredResource) -> ExamGeneratorResponse:
    return ExamGeneratorResponse(
        resource_id=res.resource_id,
        tenant_id=res.tenant_id,
        actor_id=res.actor_id,
        version=res.version,
        status=res.status,
        payload=res.payload,
        payload_sha256=res.payload_sha256,
        created_at=res.created_at,
        updated_at=res.updated_at,
    )


class ExamGeneratorService:
    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type="com.strataiq.r42.exam_generator.v1",
            source_uri=SOURCE_URI,
            db_path=db_path,
        )
        self._ensure_domain_table()

    def _ensure_domain_table(self) -> None:
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {DOMAIN_TABLE} (
                    variant_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    student_seed_hash TEXT NOT NULL,
                    questions_json TEXT NOT NULL,
                    rubric_json TEXT NOT NULL,
                    solvable_pct REAL NOT NULL,
                    latency_ms REAL NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            self.repo._conn.commit()

    def create(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: ExamGeneratorCreateRequest,
    ) -> tuple[ExamGeneratorResponse, bool]:
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=request.model_dump(),
            units=1,
            cost_micro_usd=25,
        )
        return _to_response(res), created

    def list_active(self, *, tenant_id: str) -> list[ExamGeneratorResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> ExamGeneratorResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: ExamGeneratorUpdateRequest,
    ) -> ExamGeneratorResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.course_code is not None:
            payload["course_code"] = request.course_code
        if request.anti_cheat_variants_enabled is not None:
            payload["anti_cheat_variants_enabled"] = request.anti_cheat_variants_enabled
        updated = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=payload,
            status=request.status,
            units=1,
            cost_micro_usd=15,
        )
        return _to_response(updated)

    def soft_delete(self, *, tenant_id: str, actor_id: str, resource_id: str) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )

    def generate_exams(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: GenerateExamsRequest,
    ) -> GenerateExamsResponse:
        t0 = time.perf_counter()
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        topo_order = _check_dag_acyclic(request.concept_edges)

        # SymPy-equivalent domain check: quadratic a*x^2 + b*x + c = 0 requires a != 0 and disc >= 0
        discriminant = (request.coeff_b * request.coeff_b) - (4 * request.coeff_a * request.coeff_c)
        if request.coeff_a == 0 or discriminant < 0:
            raise R42DomainError(
                status_code=400,
                code="DEGENERATE_PARAMS",
                message=(
                    "Degenerate problem parameters rejected by symbolic domain check "
                    "(requires coeff_a != 0 and real discriminant >= 0)"
                ),
            )

        variants_out: list[dict[str, Any]] = []
        now = time.time()
        with self.repo._lock:
            for student_key in request.student_keys:
                seed_hex = _derive_variant_seed(tenant_id, student_key, topo_order[0])
                shift = (int(seed_hex[:4], 16) % 5) + 1
                a = request.coeff_a
                r1 = shift
                r2 = shift + 2
                # Guaranteed integer-solvable factored quadratic: a*(x - r1)*(x - r2) = 0
                b_val = -a * (r1 + r2)
                c_val = a * r1 * r2
                questions = [
                    {
                        "concept": concept,
                        "prompt": (
                            f"[{concept}] Solve {a}x^2 + ({b_val})x + ({c_val}) = 0 for real roots."
                        ),
                        "verified_roots": [r1, r2],
                    }
                    for concept in topo_order
                ]
                rubric = {
                    "full_credit_points": 100,
                    "steps": ["factor_polynomial", "verify_discriminant", "substitute_roots"],
                    "verified_roots": [r1, r2],
                }
                variant_id = f"exv_{uuid.uuid4().hex[:12]}"
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
                self.repo._conn.execute(
                    f"""
                    INSERT INTO {DOMAIN_TABLE} (
                        variant_id, tenant_id, resource_id, actor_id, student_seed_hash,
                        questions_json, rubric_json, solvable_pct, latency_ms, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        variant_id,
                        tenant_id,
                        resource_id,
                        actor_id,
                        seed_hex[:24],
                        json.dumps(questions, sort_keys=True),
                        json.dumps(rubric, sort_keys=True),
                        100.0,
                        latency_ms,
                        now,
                    ),
                )
                variants_out.append(
                    {
                        "variant_id": variant_id,
                        "student_seed_hash": seed_hex[:24],
                        "question_count": len(questions),
                        "verified_roots": [r1, r2],
                    }
                )
            self.repo._conn.commit()

        total_latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return GenerateExamsResponse(
            resource_id=resource_id,
            topological_order=topo_order,
            variants_generated=len(variants_out),
            solvable_pct=100.0,
            variants=variants_out,
            latency_ms=total_latency_ms,
            sla_met=total_latency_ms < EXAM_SLA_MS,
        )

    def list_variants(self, *, tenant_id: str, resource_id: str) -> list[dict[str, Any]]:
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        with self.repo._lock:
            rows = self.repo._conn.execute(
                f"""
                SELECT variant_id, student_seed_hash, solvable_pct, latency_ms, created_at
                FROM {DOMAIN_TABLE}
                WHERE tenant_id = ? AND resource_id = ?
                ORDER BY created_at DESC
                """,
                (tenant_id, resource_id),
            ).fetchall()
        return [
            {
                "variant_id": row[0],
                "student_seed_hash": row[1],
                "solvable_pct": row[2],
                "latency_ms": row[3],
                "created_at": row[4],
            }
            for row in rows
        ]

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        yield from self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE_LOCK = threading.Lock()
_SERVICE_INSTANCE: ExamGeneratorService | None = None


def get_f77_service() -> ExamGeneratorService:
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        if _SERVICE_INSTANCE is None:
            _SERVICE_INSTANCE = ExamGeneratorService()
        return _SERVICE_INSTANCE


def reset_f77_service(db_path: str | None = None) -> ExamGeneratorService:
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        _SERVICE_INSTANCE = ExamGeneratorService(db_path=db_path)
        return _SERVICE_INSTANCE
