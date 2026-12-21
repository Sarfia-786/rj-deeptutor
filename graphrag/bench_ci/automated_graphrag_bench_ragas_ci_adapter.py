"""R42-F58 Automated GraphRAG-Bench & RAGAS CI canonical adapter."""

from __future__ import annotations

from collections.abc import Iterator
import re
import time
from typing import Any
import uuid

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    SQLiteR42FeatureRepository,
    StoredResource,
)

FEATURE_ID = "R42-F58"
STATE_TABLE = "r42_f58_bench_ci_state"
LEDGER_TABLE = "r42_f58_bench_ci_usage_ledger"
DOMAIN_TABLE = "r42_f58_eval_runs"


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


class BenchCiCreateRequest(BaseModel):
    suite_name: str = Field(min_length=2, max_length=128)
    min_faithfulness: float = Field(default=0.80, ge=0.0, le=1.0)
    min_exact_match: float = Field(default=0.50, ge=0.0, le=1.0)


class BenchCiUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    min_faithfulness: float | None = Field(default=None, ge=0.0, le=1.0)
    status: str | None = None


class BenchCiResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload_sha256: str
    suite_name: str
    min_faithfulness: float
    min_exact_match: float
    created_at: float
    updated_at: float


class EvalCaseInput(BaseModel):
    question: str = Field(min_length=1)
    expected_answer: str = Field(min_length=1)
    predicted_answer: str = Field(min_length=1)
    retrieved_contexts: list[str] = Field(min_length=1)
    judge_score: float | None = Field(default=None, ge=0.0, le=1.0)


class RunBenchRequest(BaseModel):
    cases: list[EvalCaseInput] = Field(min_length=1, max_length=200)
    detect_judge_bias: bool = True


class RunBenchResponse(BaseModel):
    eval_id: str
    resource_id: str
    tenant_id: str
    precision_score: float
    recall_score: float
    faithfulness_score: float
    exact_match_score: float
    regression_detected: bool
    elapsed_ms: float
    sla_met: bool
    fallback_used: bool


def _to_response(res: StoredResource) -> BenchCiResponse:
    p = res.payload
    return BenchCiResponse(
        resource_id=res.resource_id,
        tenant_id=res.tenant_id,
        actor_id=res.actor_id,
        version=res.version,
        status=res.status,
        payload_sha256=res.payload_sha256,
        suite_name=str(p["suite_name"]),
        min_faithfulness=float(p["min_faithfulness"]),
        min_exact_match=float(p["min_exact_match"]),
        created_at=res.created_at,
        updated_at=res.updated_at,
    )


class BenchCiService:
    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            source_uri="/r42/f58/bench-ci",
            event_type="com.strataiq.r42.bench_ci.v1",
            db_path=db_path,
        )
        self._ensure_domain_table()

    def _ensure_domain_table(self) -> None:
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {DOMAIN_TABLE} (
                    eval_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    precision_score REAL NOT NULL,
                    recall_score REAL NOT NULL,
                    faithfulness_score REAL NOT NULL,
                    exact_match_score REAL NOT NULL,
                    regression_detected INTEGER NOT NULL DEFAULT 0,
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
        request: BenchCiCreateRequest,
    ) -> tuple[BenchCiResponse, bool]:
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=request.model_dump(),
            units=1,
            cost_micro_usd=30,
        )
        return _to_response(res), created

    def list_active(self, *, tenant_id: str) -> list[BenchCiResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> BenchCiResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: BenchCiUpdateRequest,
    ) -> BenchCiResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.min_faithfulness is not None:
            payload["min_faithfulness"] = request.min_faithfulness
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

    def run_eval(
        self, *, tenant_id: str, resource_id: str, request: RunBenchRequest
    ) -> RunBenchResponse:
        started = time.perf_counter()
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        min_faith = float(res.payload["min_faithfulness"])
        min_em = float(res.payload["min_exact_match"])

        precisions: list[float] = []
        recalls: list[float] = []
        faiths: list[float] = []
        exact_matches: list[float] = []
        judge_bias_triggered = False

        for case in request.cases:
            exp_toks = _tokens(case.expected_answer)
            pred_toks = _tokens(case.predicted_answer)
            ctx_toks = _tokens(" ".join(case.retrieved_contexts))

            overlap = len(exp_toks & pred_toks)
            prec = overlap / max(1, len(pred_toks))
            rec = overlap / max(1, len(exp_toks))
            faith_det = len(pred_toks & ctx_toks) / max(1, len(pred_toks))
            em = (
                1.0
                if case.expected_answer.strip().lower() == case.predicted_answer.strip().lower()
                else 0.0
            )

            # If judge score diverges sharply from deterministic faithfulness (>0.35), blend exact-match mix
            if request.detect_judge_bias and case.judge_score is not None:
                if abs(case.judge_score - faith_det) > 0.35:
                    judge_bias_triggered = True
                    faith = 0.5 * faith_det + 0.5 * em
                else:
                    faith = 0.6 * faith_det + 0.4 * case.judge_score
            else:
                faith = faith_det

            precisions.append(prec)
            recalls.append(rec)
            faiths.append(faith)
            exact_matches.append(em)

        n = len(request.cases)
        avg_p = round(sum(precisions) / n, 4)
        avg_r = round(sum(recalls) / n, 4)
        avg_f = round(sum(faiths) / n, 4)
        avg_em = round(sum(exact_matches) / n, 4)
        regression = (avg_f < min_faith) or (avg_em < min_em)
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)

        eval_id = f"eval_{uuid.uuid4().hex[:16]}"
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                INSERT INTO {DOMAIN_TABLE} (
                    eval_id, tenant_id, resource_id, precision_score, recall_score,
                    faithfulness_score, exact_match_score, regression_detected, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    eval_id,
                    tenant_id,
                    resource_id,
                    avg_p,
                    avg_r,
                    avg_f,
                    avg_em,
                    1 if regression else 0,
                    time.time(),
                ),
            )
            self.repo._conn.commit()

        return RunBenchResponse(
            eval_id=eval_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            precision_score=avg_p,
            recall_score=avg_r,
            faithfulness_score=avg_f,
            exact_match_score=avg_em,
            regression_detected=regression,
            elapsed_ms=elapsed_ms,
            sla_met=elapsed_ms < 300_000.0,
            fallback_used=judge_bias_triggered,
        )

    def ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE: BenchCiService | None = None


def get_f58_service(db_path: str | None = None) -> BenchCiService:
    global _SERVICE
    if _SERVICE is None or (db_path is not None and _SERVICE.repo.db_path != db_path):
        _SERVICE = BenchCiService(db_path=db_path)
    return _SERVICE


def reset_f58_service() -> None:
    global _SERVICE
    _SERVICE = None
