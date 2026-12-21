"""Layer 2 canonical adapter for R42-F80 (Autonomous Natural-Language AI Execution)."""

from __future__ import annotations

from collections.abc import Iterator
import hashlib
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

FEATURE_ID = "R42-F80"
STATE_TABLE = "r42_f80_autonomous_nl_exec_state"
LEDGER_TABLE = "r42_f80_usage_ledger"
DOMAIN_TABLE = "r42_f80_execution_runs"
SOURCE_URI = "/r42/f80/autonomous-nl-exec"
MCP_TOOLS = frozenset(
    {
        "build_lightrag_knowledge_graph",
        "run_multiagent_tutor_loop",
        "render_math_or_video_lesson",
        "cowrite_cited_manuscript",
        "manage_api_keypool_quota",
    }
)
HITL_APPROVER_ROLES = frozenset({"admin", "instructor", "researcher"})


class AutonomousExecCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    max_graph_extract_usd: float = Field(default=200.0, gt=0.0, le=100000.0)
    verify_symbolic_math_sympy: bool = True
    keypool_failover_enforced: bool = True
    require_hitl_approval: bool = True


class AutonomousExecUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    max_graph_extract_usd: float | None = Field(default=None, gt=0.0, le=100000.0)
    require_hitl_approval: bool | None = None
    status: str | None = None


class AutonomousExecResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload: dict[str, Any]
    payload_sha256: str
    created_at: float
    updated_at: float


class ExecutePlanRequest(BaseModel):
    nl_instruction: str = Field(min_length=1, max_length=2000)
    mcp_tool: str = Field(min_length=1, max_length=80)
    estimated_cost_usd: float = Field(ge=0.0, le=100000.0)
    sympy_verified: bool = True


class ExecutePlanResponse(BaseModel):
    run_id: str
    resource_id: str
    mcp_tool: str
    hitl_status: str
    estimated_cost_usd: float
    keypool_failover_enforced: bool
    checkpoint_sha256: str
    latency_ms: float


class ApproveHitlRequest(BaseModel):
    run_id: str = Field(min_length=1, max_length=80)
    approval_note: str = Field(default="Approved", max_length=300)


class ApproveHitlResponse(BaseModel):
    run_id: str
    resource_id: str
    hitl_status: str
    approved_by: str
    approval_note: str


def _to_response(res: StoredResource) -> AutonomousExecResponse:
    return AutonomousExecResponse(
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


class AutonomousExecService:
    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type="com.strataiq.r42.autonomous_nl_exec.v1",
            source_uri=SOURCE_URI,
            db_path=db_path,
        )
        self._ensure_domain_table()

    def _ensure_domain_table(self) -> None:
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {DOMAIN_TABLE} (
                    run_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    mcp_tool TEXT NOT NULL,
                    nl_instruction TEXT NOT NULL,
                    estimated_cost_usd REAL NOT NULL,
                    hitl_status TEXT NOT NULL,
                    approved_by TEXT,
                    checkpoint_sha256 TEXT NOT NULL,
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
        request: AutonomousExecCreateRequest,
    ) -> tuple[AutonomousExecResponse, bool]:
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=request.model_dump(),
            units=1,
            cost_micro_usd=25,
        )
        return _to_response(res), created

    def list_active(self, *, tenant_id: str) -> list[AutonomousExecResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> AutonomousExecResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: AutonomousExecUpdateRequest,
    ) -> AutonomousExecResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.max_graph_extract_usd is not None:
            payload["max_graph_extract_usd"] = request.max_graph_extract_usd
        if request.require_hitl_approval is not None:
            payload["require_hitl_approval"] = request.require_hitl_approval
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

    def execute_plan(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: ExecutePlanRequest,
    ) -> ExecutePlanResponse:
        t0 = time.perf_counter()
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)

        if request.mcp_tool not in MCP_TOOLS:
            raise R42DomainError(
                status_code=400,
                code="UNKNOWN_MCP_TOOL",
                message=f"Unsupported MCP tool: {request.mcp_tool}",
            )

        max_usd = float(res.payload.get("max_graph_extract_usd", 200.0))
        if request.estimated_cost_usd > max_usd:
            raise R42DomainError(
                status_code=429,
                code="BUDGET_CEILING_EXCEEDED",
                message="Estimated execution cost exceeds max_graph_extract_usd ceiling",
            )

        if res.payload.get("verify_symbolic_math_sympy", True) and not request.sympy_verified:
            raise R42DomainError(
                status_code=400,
                code="SYMPY_VERIFICATION_REQUIRED",
                message="Symbolic math verification via SymPy is required before execution",
            )

        require_hitl = bool(res.payload.get("require_hitl_approval", True))
        hitl_status = "awaiting_hitl_approval" if require_hitl else "completed"
        keypool_failover = bool(res.payload.get("keypool_failover_enforced", True))
        raw_checkpoint = f"{tenant_id}:{resource_id}:{request.mcp_tool}:{request.nl_instruction}"
        checkpoint_sha256 = hashlib.sha256(raw_checkpoint.encode()).hexdigest()
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        run_id = f"run_{uuid.uuid4().hex[:12]}"

        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                INSERT INTO {DOMAIN_TABLE} (
                    run_id, tenant_id, resource_id, actor_id, mcp_tool,
                    nl_instruction, estimated_cost_usd, hitl_status, approved_by,
                    checkpoint_sha256, latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    tenant_id,
                    resource_id,
                    actor_id,
                    request.mcp_tool,
                    request.nl_instruction,
                    request.estimated_cost_usd,
                    hitl_status,
                    None,
                    checkpoint_sha256,
                    latency_ms,
                    time.time(),
                ),
            )
            self.repo._conn.commit()

        return ExecutePlanResponse(
            run_id=run_id,
            resource_id=resource_id,
            mcp_tool=request.mcp_tool,
            hitl_status=hitl_status,
            estimated_cost_usd=request.estimated_cost_usd,
            keypool_failover_enforced=keypool_failover,
            checkpoint_sha256=checkpoint_sha256,
            latency_ms=latency_ms,
        )

    def approve_hitl(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        actor_roles: set[str],
        resource_id: str,
        request: ApproveHitlRequest,
    ) -> ApproveHitlResponse:
        self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        if not ({r.lower() for r in actor_roles} & HITL_APPROVER_ROLES):
            raise R42DomainError(
                status_code=403,
                code="HITL_APPROVAL_FORBIDDEN",
                message="Instructor, researcher, or admin role required for HITL approval",
            )

        with self.repo._lock:
            cur = self.repo._conn.execute(
                f"""
                UPDATE {DOMAIN_TABLE}
                SET hitl_status = ?, approved_by = ?
                WHERE run_id = ? AND tenant_id = ? AND resource_id = ?
                """,
                ("approved_and_executed", actor_id, request.run_id, tenant_id, resource_id),
            )
            self.repo._conn.commit()
            if cur.rowcount == 0:
                raise R42DomainError(
                    status_code=404,
                    code="EXECUTION_RUN_NOT_FOUND",
                    message=f"Execution run not found: {request.run_id}",
                )

        return ApproveHitlResponse(
            run_id=request.run_id,
            resource_id=resource_id,
            hitl_status="approved_and_executed",
            approved_by=actor_id,
            approval_note=request.approval_note,
        )

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        yield from self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE_LOCK = threading.Lock()
_SERVICE_INSTANCE: AutonomousExecService | None = None


def get_f80_service() -> AutonomousExecService:
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        if _SERVICE_INSTANCE is None:
            _SERVICE_INSTANCE = AutonomousExecService()
        return _SERVICE_INSTANCE


def reset_f80_service(db_path: str | None = None) -> AutonomousExecService:
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        _SERVICE_INSTANCE = AutonomousExecService(db_path=db_path)
        return _SERVICE_INSTANCE
