"""R42-F57 Interactive Manim/Code-Sim STEM Visualizer canonical adapter."""

from __future__ import annotations

import ast
from collections.abc import Iterator
import secrets
import time
from typing import Any, Literal
import uuid

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    SQLiteR42FeatureRepository,
    StoredResource,
)

FEATURE_ID = "R42-F57"
STATE_TABLE = "r42_f57_stem_visualizer_state"
LEDGER_TABLE = "r42_f57_stem_visualizer_usage_ledger"
DOMAIN_TABLE = "r42_f57_stem_visuals"

BANNED_IMPORTS = frozenset({"os", "sys", "subprocess", "socket", "shutil", "pathlib", "ctypes"})
BANNED_CALLS = frozenset({"eval", "exec", "open", "__import__", "compile", "globals", "locals"})


def _validate_manim_ast(source_code: str) -> tuple[bool, list[str]]:
    """Static AST security and syntax pre-check before sandbox execution."""
    violations: list[str] = []
    try:
        tree = ast.parse(source_code)
    except SyntaxError as exc:
        return False, [f"syntax_error:{exc.msg}"]

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in BANNED_IMPORTS:
                    violations.append(f"banned_import:{root}")
        elif isinstance(node, ast.ImportFrom) and node.module:
            root = node.module.split(".")[0]
            if root in BANNED_IMPORTS:
                violations.append(f"banned_import:{root}")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in BANNED_CALLS:
                violations.append(f"banned_call:{node.func.id}")
    return len(violations) == 0, violations


class StemVisualizerCreateRequest(BaseModel):
    scene_title: str = Field(min_length=2, max_length=128)
    engine: Literal["manim", "threejs"] = "manim"
    concept_topic: str = Field(min_length=2, max_length=128)


class StemVisualizerUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    engine: Literal["manim", "threejs"] | None = None
    status: str | None = None


class StemVisualizerResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload_sha256: str
    scene_title: str
    engine: str
    concept_topic: str
    created_at: float
    updated_at: float


class RenderVisualRequest(BaseModel):
    script_source: str = Field(min_length=1, max_length=16000)
    fps: int = Field(default=30, ge=15, le=60)


class RenderVisualResponse(BaseModel):
    visual_id: str
    resource_id: str
    tenant_id: str
    engine: str
    ast_valid: bool
    ast_violations: list[str]
    csp_header: str
    csp_nonce: str
    render_ms: float
    sla_met: bool
    fallback_used: bool
    rendered_scene_spec: dict[str, Any]


def _to_response(res: StoredResource) -> StemVisualizerResponse:
    p = res.payload
    return StemVisualizerResponse(
        resource_id=res.resource_id,
        tenant_id=res.tenant_id,
        actor_id=res.actor_id,
        version=res.version,
        status=res.status,
        payload_sha256=res.payload_sha256,
        scene_title=str(p["scene_title"]),
        engine=str(p["engine"]),
        concept_topic=str(p["concept_topic"]),
        created_at=res.created_at,
        updated_at=res.updated_at,
    )


class StemVisualizerService:
    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            source_uri="/r42/f57/stem-visualizer",
            event_type="com.strataiq.r42.stem_visualizer.v1",
            db_path=db_path,
        )
        self._ensure_domain_table()

    def _ensure_domain_table(self) -> None:
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {DOMAIN_TABLE} (
                    visual_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    engine TEXT NOT NULL,
                    ast_valid INTEGER NOT NULL DEFAULT 1,
                    csp_nonce TEXT NOT NULL,
                    render_ms REAL NOT NULL,
                    fallback_used INTEGER NOT NULL DEFAULT 0,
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
        request: StemVisualizerCreateRequest,
    ) -> tuple[StemVisualizerResponse, bool]:
        payload = request.model_dump()
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=1,
            cost_micro_usd=50,
        )
        return _to_response(res), created

    def list_active(self, *, tenant_id: str) -> list[StemVisualizerResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> StemVisualizerResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: StemVisualizerUpdateRequest,
    ) -> StemVisualizerResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.engine is not None:
            payload["engine"] = request.engine
        updated = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=payload,
            status=request.status,
            units=1,
            cost_micro_usd=20,
        )
        return _to_response(updated)

    def soft_delete(self, *, tenant_id: str, actor_id: str, resource_id: str) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )

    def render_visual(
        self, *, tenant_id: str, resource_id: str, request: RenderVisualRequest
    ) -> RenderVisualResponse:
        started = time.perf_counter()
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        engine = str(res.payload["engine"])
        ast_valid, violations = _validate_manim_ast(request.script_source)
        fallback_used = not ast_valid
        nonce = secrets.token_urlsafe(16)
        csp = (
            f"default-src 'none'; script-src 'nonce-{nonce}'; "
            "style-src 'unsafe-inline'; sandbox allow-scripts;"
        )
        scene_spec = (
            {
                "mode": "sandboxed_ast_verified",
                "engine": engine,
                "fps": request.fps,
                "topic": res.payload["concept_topic"],
            }
            if ast_valid
            else {
                "mode": "safe_parametric_fallback",
                "engine": "threejs",
                "fps": request.fps,
                "topic": res.payload["concept_topic"],
                "blocked_reasons": violations,
            }
        )
        render_ms = round((time.perf_counter() - started) * 1000.0, 3)
        visual_id = f"vis_{uuid.uuid4().hex[:16]}"
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                INSERT INTO {DOMAIN_TABLE} (
                    visual_id, tenant_id, resource_id, engine, ast_valid,
                    csp_nonce, render_ms, fallback_used, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    visual_id,
                    tenant_id,
                    resource_id,
                    engine,
                    1 if ast_valid else 0,
                    nonce,
                    render_ms,
                    1 if fallback_used else 0,
                    time.time(),
                ),
            )
            self.repo._conn.commit()

        return RenderVisualResponse(
            visual_id=visual_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            engine=engine,
            ast_valid=ast_valid,
            ast_violations=violations,
            csp_header=csp,
            csp_nonce=nonce,
            render_ms=render_ms,
            sla_met=render_ms < 8000.0,
            fallback_used=fallback_used,
            rendered_scene_spec=scene_spec,
        )

    def ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE: StemVisualizerService | None = None


def get_f57_service(db_path: str | None = None) -> StemVisualizerService:
    global _SERVICE
    if _SERVICE is None or (db_path is not None and _SERVICE.repo.db_path != db_path):
        _SERVICE = StemVisualizerService(db_path=db_path)
    return _SERVICE


def reset_f57_service() -> None:
    global _SERVICE
    _SERVICE = None
