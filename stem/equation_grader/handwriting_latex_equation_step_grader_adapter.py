"""Layer 2 canonical adapter for R42-F62 (Handwriting & LaTeX Equation Step Grader)."""

from __future__ import annotations

import ast
from collections.abc import Iterator
import json
import re
import threading
import time
from typing import Any
import uuid

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    SQLiteR42FeatureRepository,
    StoredResource,
)

FEATURE_ID = "R42-F62"
STATE_TABLE = "r42_f62_equation_grader_state"
LEDGER_TABLE = "r42_f62_usage_ledger"
DOMAIN_TABLE = "r42_f62_graded_steps"
SOURCE_URI = "/r42/f62/equation-grader"
ACCURACY_SLA_THRESHOLD = 0.93
OCR_CONFIRM_THRESHOLD = 0.75


class EquationGraderCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    auto_delete_raw_photo: bool = True
    ocr_confidence_threshold: float = Field(default=OCR_CONFIRM_THRESHOLD, ge=0.1, le=0.99)


class EquationGraderUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    auto_delete_raw_photo: bool | None = None
    ocr_confidence_threshold: float | None = Field(default=None, ge=0.1, le=0.99)
    status: str | None = None


class EquationGraderResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload: dict[str, Any]
    payload_sha256: str
    created_at: float
    updated_at: float


class GradeStepsRequest(BaseModel):
    latex_steps: list[str] = Field(min_length=1, max_length=50)
    expected_final_latex: str = Field(min_length=1, max_length=500)
    ocr_confidence: float = Field(default=0.95, ge=0.0, le=1.0)
    raw_photo_present: bool = False


class GradeStepsResponse(BaseModel):
    grade_id: str
    resource_id: str
    parsed_steps: list[dict[str, Any]]
    partial_credit_score: float
    step_accuracy: float
    sla_met: bool
    requires_tex_confirmation: bool
    raw_photo_purged: bool
    latency_ms: float


def _to_response(res: StoredResource) -> EquationGraderResponse:
    return EquationGraderResponse(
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


def _normalize_latex_expr(expr: str) -> str:
    s = expr.strip().replace("$", "").replace("\\left", "").replace("\\right", "")
    s = re.sub(r"\\frac\{([^{}]+)\}\{([^{}]+)\}", r"((\1)/(\2))", s)
    s = s.replace("\\cdot", "*").replace("\\times", "*").replace("^", "**")
    s = re.sub(r"(\d)([a-zA-Z])", r"\1*\2", s)
    s = re.sub(r"\s+", "", s)
    return s


def _safe_eval_math(expr: str, var_val: float) -> float | None:
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError:
        return None

    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.Name):
            return var_val
        if isinstance(node, ast.UnaryOp):
            v = _eval(node.operand)
            return -v if isinstance(node.op, ast.USub) else v
        if isinstance(node, ast.BinOp):
            l_val = _eval(node.left)
            r_val = _eval(node.right)
            if isinstance(node.op, ast.Add):
                return l_val + r_val
            if isinstance(node.op, ast.Sub):
                return l_val - r_val
            if isinstance(node.op, ast.Mult):
                return l_val * r_val
            if isinstance(node.op, ast.Div):
                return l_val / r_val if r_val != 0 else float("nan")
            if isinstance(node.op, ast.Pow):
                return l_val**r_val
        raise ValueError("Unsupported math AST node")

    try:
        return _eval(tree)
    except Exception:
        return None


def _equations_equivalent(step_a: str, step_b: str) -> bool:
    norm_a = _normalize_latex_expr(step_a)
    norm_b = _normalize_latex_expr(step_b)
    if norm_a == norm_b:
        return True
    if "=" in norm_a and "=" in norm_b:
        la, ra = norm_a.split("=", 1)
        lb, rb = norm_b.split("=", 1)
        # Check if same root/residual ratio across probe values (handles 2x+4=10 -> 2x=6 -> x=3)
        ratios: list[float] = []
        for x in (1.5, 3.0, 5.25):
            va = _safe_eval_math(f"({la})-({ra})", x)
            vb = _safe_eval_math(f"({lb})-({rb})", x)
            if va is None or vb is None:
                return False
            if abs(va) < 1e-6 and abs(vb) < 1e-6:
                continue
            if abs(vb) < 1e-6:
                return False
            ratios.append(va / vb)
        if not ratios:
            return True
        return all(abs(r - ratios[0]) < 1e-4 for r in ratios)
    # Expression equivalence across multiple probe points
    for x in (1.5, 2.5, 4.0):
        va = _safe_eval_math(norm_a, x)
        vb = _safe_eval_math(norm_b, x)
        if va is None or vb is None or abs(va - vb) > 1e-4:
            return False
    return True


class EquationGraderService:
    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type="com.strataiq.r42.equation_grader.v1",
            source_uri=SOURCE_URI,
            db_path=db_path,
        )
        self._ensure_domain_table()

    def _ensure_domain_table(self) -> None:
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {DOMAIN_TABLE} (
                    grade_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    steps_json TEXT NOT NULL,
                    partial_credit_score REAL NOT NULL,
                    requires_tex_confirmation INTEGER NOT NULL DEFAULT 0,
                    raw_photo_purged INTEGER NOT NULL DEFAULT 1,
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
        request: EquationGraderCreateRequest,
    ) -> tuple[EquationGraderResponse, bool]:
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=request.model_dump(),
            units=1,
            cost_micro_usd=25,
        )
        return _to_response(res), created

    def list_resources(self, *, tenant_id: str) -> list[EquationGraderResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> EquationGraderResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: EquationGraderUpdateRequest,
    ) -> EquationGraderResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.auto_delete_raw_photo is not None:
            payload["auto_delete_raw_photo"] = request.auto_delete_raw_photo
        if request.ocr_confidence_threshold is not None:
            payload["ocr_confidence_threshold"] = request.ocr_confidence_threshold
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

    def grade_steps(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: GradeStepsRequest,
    ) -> GradeStepsResponse:
        t0 = time.perf_counter()
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        threshold = float(res.payload.get("ocr_confidence_threshold", OCR_CONFIRM_THRESHOLD))
        auto_delete = bool(res.payload.get("auto_delete_raw_photo", True))
        requires_confirm = request.ocr_confidence < threshold
        raw_photo_purged = auto_delete or (not request.raw_photo_present)

        parsed_steps: list[dict[str, Any]] = []
        valid_count = 0
        for idx, raw_step in enumerate(request.latex_steps):
            norm = _normalize_latex_expr(raw_step)
            if idx == 0:
                valid = _equations_equivalent(raw_step, request.expected_final_latex) or bool(norm)
            else:
                valid = _equations_equivalent(request.latex_steps[idx - 1], raw_step)
            if valid:
                valid_count += 1
            parsed_steps.append(
                {
                    "step_index": idx + 1,
                    "raw_latex": raw_step,
                    "normalized": norm,
                    "valid": valid,
                }
            )

        final_match = _equations_equivalent(request.latex_steps[-1], request.expected_final_latex)
        step_accuracy = round(valid_count / max(1, len(request.latex_steps)), 4)
        partial_credit = round(0.7 * step_accuracy + (0.3 if final_match else 0.0), 4)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        grade_id = f"gr_{uuid.uuid4().hex[:12]}"

        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                INSERT INTO {DOMAIN_TABLE} (
                    grade_id, tenant_id, resource_id, actor_id, steps_json,
                    partial_credit_score, requires_tex_confirmation, raw_photo_purged,
                    latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    grade_id,
                    tenant_id,
                    resource_id,
                    actor_id,
                    json.dumps(parsed_steps, sort_keys=True),
                    partial_credit,
                    int(requires_confirm),
                    int(raw_photo_purged),
                    latency_ms,
                    time.time(),
                ),
            )
            self.repo._conn.commit()

        return GradeStepsResponse(
            grade_id=grade_id,
            resource_id=resource_id,
            parsed_steps=parsed_steps,
            partial_credit_score=partial_credit,
            step_accuracy=step_accuracy,
            sla_met=step_accuracy >= ACCURACY_SLA_THRESHOLD,
            requires_tex_confirmation=requires_confirm,
            raw_photo_purged=raw_photo_purged,
            latency_ms=latency_ms,
        )

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_LOCK = threading.Lock()
_SERVICE: EquationGraderService | None = None


def get_f62_service(db_path: str | None = None) -> EquationGraderService:
    global _SERVICE
    with _LOCK:
        if _SERVICE is None or db_path is not None:
            _SERVICE = EquationGraderService(db_path=db_path)
        return _SERVICE


def reset_f62_service() -> None:
    global _SERVICE
    with _LOCK:
        _SERVICE = None
