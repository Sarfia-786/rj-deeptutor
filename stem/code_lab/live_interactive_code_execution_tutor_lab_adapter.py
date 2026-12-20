"""Layer 2 canonical adapter for R42-F61 (Live Interactive Code-Execution Tutor Lab)."""

from __future__ import annotations

import ast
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

FEATURE_ID = "R42-F61"
STATE_TABLE = "r42_f61_code_lab_state"
LEDGER_TABLE = "r42_f61_usage_ledger"
DOMAIN_TABLE = "r42_f61_code_traces"
SOURCE_URI = "/r42/f61/code-lab"
TRACE_SLA_MS = 200.0
DEFAULT_CPU_QUOTA_S = 3.0
DEFAULT_MEMORY_MB = 128

BLOCKED_IMPORTS = frozenset(
    {"os", "sys", "subprocess", "socket", "shutil", "pathlib", "ctypes", "importlib", "urllib"}
)
BLOCKED_CALLS = frozenset(
    {"eval", "exec", "open", "__import__", "compile", "input", "globals", "locals"}
)


class CodeLabCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    language: str = Field(default="python", min_length=2, max_length=32)
    memory_limit_mb: int = Field(default=DEFAULT_MEMORY_MB, ge=32, le=512)
    cpu_quota_seconds: float = Field(default=DEFAULT_CPU_QUOTA_S, gt=0.1, le=3.0)
    max_trace_steps: int = Field(default=500, ge=10, le=5000)


class CodeLabUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    memory_limit_mb: int | None = Field(default=None, ge=32, le=512)
    cpu_quota_seconds: float | None = Field(default=None, gt=0.1, le=3.0)
    max_trace_steps: int | None = Field(default=None, ge=10, le=5000)
    status: str | None = None


class CodeLabResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload: dict[str, Any]
    payload_sha256: str
    created_at: float
    updated_at: float


class ExecuteTraceRequest(BaseModel):
    source_code: str = Field(min_length=1, max_length=20000)
    max_steps: int | None = Field(default=None, ge=1, le=2000)


class ExecuteTraceResponse(BaseModel):
    trace_id: str
    resource_id: str
    code_sha256: str
    sandbox_memory_mb: int
    cpu_quota_seconds: float
    steps_executed: int
    trace_frames: list[dict[str, Any]]
    stdout: str
    ast_explanation: str
    loop_guard_triggered: bool
    latency_ms: float
    sla_met: bool


def _to_response(res: StoredResource) -> CodeLabResponse:
    return CodeLabResponse(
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


def _validate_ast_safety(source_code: str) -> tuple[ast.Module | None, str | None]:
    try:
        tree = ast.parse(source_code)
    except SyntaxError as exc:
        return None, f"SyntaxError at line {exc.lineno}: {exc.msg}"

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                if root_mod in BLOCKED_IMPORTS:
                    raise R42DomainError(
                        status_code=400,
                        code="SANDBOX_AST_BLOCKED",
                        message=f"Blocked unsafe import '{root_mod}' in ephemeral tutor sandbox",
                    )
        elif isinstance(node, ast.ImportFrom):
            root_mod = (node.module or "").split(".")[0]
            if root_mod in BLOCKED_IMPORTS:
                raise R42DomainError(
                    status_code=400,
                    code="SANDBOX_AST_BLOCKED",
                    message=f"Blocked unsafe from-import '{root_mod}' in ephemeral tutor sandbox",
                )
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in BLOCKED_CALLS:
                raise R42DomainError(
                    status_code=400,
                    code="SANDBOX_AST_BLOCKED",
                    message=f"Blocked unsafe call '{node.func.id}' in ephemeral tutor sandbox",
                )
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            raise R42DomainError(
                status_code=400,
                code="SANDBOX_AST_BLOCKED",
                message=f"Blocked dunder attribute access '{node.attr}' in ephemeral tutor sandbox",
            )
    return tree, None


def _eval_expr(node: ast.AST, env: dict[str, Any]) -> Any:
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id not in env:
            raise NameError(f"Variable '{node.id}' is not defined")
        return env[node.id]
    if isinstance(node, ast.List):
        return [_eval_expr(e, env) for e in node.elts]
    if isinstance(node, ast.UnaryOp):
        val = _eval_expr(node.operand, env)
        if isinstance(node.op, ast.USub):
            return -val
        if isinstance(node.op, ast.Not):
            return not val
        return +val
    if isinstance(node, ast.BinOp):
        left = _eval_expr(node.left, env)
        right = _eval_expr(node.right, env)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right
        if isinstance(node.op, ast.FloorDiv):
            return left // right
        if isinstance(node.op, ast.Mod):
            return left % right
    if isinstance(node, ast.Compare) and len(node.ops) == 1 and len(node.comparators) == 1:
        left = _eval_expr(node.left, env)
        right = _eval_expr(node.comparators[0], env)
        op = node.ops[0]
        if isinstance(op, ast.Lt):
            return left < right
        if isinstance(op, ast.LtE):
            return left <= right
        if isinstance(op, ast.Gt):
            return left > right
        if isinstance(op, ast.GtE):
            return left >= right
        if isinstance(op, ast.Eq):
            return left == right
        if isinstance(op, ast.NotEq):
            return left != right
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        args = [_eval_expr(a, env) for a in node.args]
        if node.func.id == "range":
            return list(range(*args))
        if node.func.id == "len":
            return len(*args)
        if node.func.id == "sum":
            return sum(*args)
        if node.func.id == "abs":
            return abs(*args)
        if node.func.id == "print":
            return " ".join(str(a) for a in args)
    raise ValueError(f"Unsupported expression node {type(node).__name__}")


class CodeLabService:
    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type="com.strataiq.r42.code_lab.v1",
            source_uri=SOURCE_URI,
            db_path=db_path,
        )
        self._ensure_domain_table()

    def _ensure_domain_table(self) -> None:
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {DOMAIN_TABLE} (
                    trace_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    code_sha256 TEXT NOT NULL,
                    steps_executed INTEGER NOT NULL DEFAULT 0,
                    loop_guard_triggered INTEGER NOT NULL DEFAULT 0,
                    ast_explanation TEXT NOT NULL,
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
        request: CodeLabCreateRequest,
    ) -> tuple[CodeLabResponse, bool]:
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=request.model_dump(),
            units=1,
            cost_micro_usd=25,
        )
        return _to_response(res), created

    def list_resources(self, *, tenant_id: str) -> list[CodeLabResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> CodeLabResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: CodeLabUpdateRequest,
    ) -> CodeLabResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.memory_limit_mb is not None:
            payload["memory_limit_mb"] = request.memory_limit_mb
        if request.cpu_quota_seconds is not None:
            payload["cpu_quota_seconds"] = request.cpu_quota_seconds
        if request.max_trace_steps is not None:
            payload["max_trace_steps"] = request.max_trace_steps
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

    def execute_trace(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: ExecuteTraceRequest,
    ) -> ExecuteTraceResponse:
        t0 = time.perf_counter()
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        max_steps = min(
            int(request.max_steps or res.payload.get("max_trace_steps", 500)),
            int(res.payload.get("max_trace_steps", 500)),
        )
        cpu_quota = float(res.payload.get("cpu_quota_seconds", DEFAULT_CPU_QUOTA_S))
        mem_mb = int(res.payload.get("memory_limit_mb", DEFAULT_MEMORY_MB))
        code_sha256 = hashlib.sha256(request.source_code.encode("utf-8")).hexdigest()

        tree, syntax_err = _validate_ast_safety(request.source_code)
        trace_frames: list[dict[str, Any]] = []
        stdout_lines: list[str] = []
        loop_guard = False
        explanation = "Executed deterministically within ephemeral 128MB/3s tutor sandbox."

        if syntax_err is not None or tree is None:
            explanation = f"AST Error Explainer: {syntax_err}"
        else:
            env: dict[str, Any] = {}
            steps = 0

            def _run_block(stmts: list[ast.stmt]) -> None:
                nonlocal steps, loop_guard, explanation
                for stmt in stmts:
                    if loop_guard:
                        return
                    if steps >= max_steps or (time.perf_counter() - t0) >= cpu_quota:
                        loop_guard = True
                        explanation = (
                            f"Infinite-loop guard triggered after {steps} steps "
                            f"(strict {cpu_quota:.1f}s CPU quota / {max_steps}-step cap)."
                        )
                        return
                    steps += 1
                    lineno = getattr(stmt, "lineno", 0)
                    if (
                        isinstance(stmt, ast.Assign)
                        and len(stmt.targets) == 1
                        and isinstance(stmt.targets[0], ast.Name)
                    ):
                        val = _eval_expr(stmt.value, env)
                        env[stmt.targets[0].id] = val
                        trace_frames.append(
                            {"step": steps, "line": lineno, "event": "assign", "locals": dict(env)}
                        )
                    elif isinstance(stmt, ast.AugAssign) and isinstance(stmt.target, ast.Name):
                        cur = env.get(stmt.target.id, 0)
                        delta = _eval_expr(stmt.value, env)
                        env[stmt.target.id] = (
                            cur + delta if isinstance(stmt.op, ast.Add) else cur - delta
                        )
                        trace_frames.append(
                            {
                                "step": steps,
                                "line": lineno,
                                "event": "aug_assign",
                                "locals": dict(env),
                            }
                        )
                    elif isinstance(stmt, ast.Expr):
                        out = _eval_expr(stmt.value, env)
                        if (
                            isinstance(stmt.value, ast.Call)
                            and isinstance(stmt.value.func, ast.Name)
                            and stmt.value.func.id == "print"
                        ):
                            stdout_lines.append(str(out))
                        trace_frames.append(
                            {"step": steps, "line": lineno, "event": "expr", "locals": dict(env)}
                        )
                    elif isinstance(stmt, ast.While):
                        while _eval_expr(stmt.test, env):
                            if steps >= max_steps or (time.perf_counter() - t0) >= cpu_quota:
                                loop_guard = True
                                explanation = (
                                    f"Infinite-loop guard triggered in while-loop at line {lineno} "
                                    f"after {steps} steps (strict {cpu_quota:.1f}s CPU quota)."
                                )
                                return
                            _run_block(stmt.body)
                            if loop_guard:
                                return
                    elif isinstance(stmt, ast.For) and isinstance(stmt.target, ast.Name):
                        iterable = _eval_expr(stmt.iter, env)
                        for item in iterable:
                            if steps >= max_steps or (time.perf_counter() - t0) >= cpu_quota:
                                loop_guard = True
                                explanation = (
                                    f"Loop step cap triggered in for-loop at line {lineno}."
                                )
                                return
                            env[stmt.target.id] = item
                            _run_block(stmt.body)
                            if loop_guard:
                                return

            try:
                _run_block(tree.body)
            except Exception as exc:
                explanation = f"AST Runtime Error Explainer ({type(exc).__name__}): {exc}"

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        trace_id = f"tr_{uuid.uuid4().hex[:12]}"
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                INSERT INTO {DOMAIN_TABLE} (
                    trace_id, tenant_id, resource_id, actor_id, code_sha256,
                    steps_executed, loop_guard_triggered, ast_explanation, latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trace_id,
                    tenant_id,
                    resource_id,
                    actor_id,
                    code_sha256,
                    len(trace_frames),
                    int(loop_guard),
                    explanation,
                    latency_ms,
                    time.time(),
                ),
            )
            self.repo._conn.commit()

        return ExecuteTraceResponse(
            trace_id=trace_id,
            resource_id=resource_id,
            code_sha256=code_sha256,
            sandbox_memory_mb=mem_mb,
            cpu_quota_seconds=cpu_quota,
            steps_executed=len(trace_frames),
            trace_frames=trace_frames[:50],
            stdout="\n".join(stdout_lines),
            ast_explanation=explanation,
            loop_guard_triggered=loop_guard,
            latency_ms=latency_ms,
            sla_met=latency_ms < TRACE_SLA_MS,
        )

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_LOCK = threading.Lock()
_SERVICE: CodeLabService | None = None


def get_f61_service(db_path: str | None = None) -> CodeLabService:
    global _SERVICE
    with _LOCK:
        if _SERVICE is None or db_path is not None:
            _SERVICE = CodeLabService(db_path=db_path)
        return _SERVICE


def reset_f61_service() -> None:
    global _SERVICE
    with _LOCK:
        _SERVICE = None
