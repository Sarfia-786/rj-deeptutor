"""R42-F04: R09 Programmatic Math/STEM Video Gen production service."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    SQLiteR42FeatureRepository,
    StoredResource,
    compute_sha256_hex,
    validate_dag_kahn,
)

FEATURE_ID = "R42-F04"
STATE_TABLE = "rj_deeptutor_core_f04_state_f04"
LEDGER_TABLE = "rj_deeptutor_core_f04_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.r09_programmatic_math_stem_video_gen.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/r09-programmatic-math-stem-video-gen"


class SceneNodeInput(BaseModel):
    scene_id: str = Field(min_length=1, max_length=64)
    latex_formula: str = Field(min_length=1, max_length=512)
    duration_sec: float = Field(gt=0.0, le=120.0)
    depends_on: list[str] = Field(default_factory=list)


class StemVideoCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    fps: int = Field(default=30, ge=15, le=60)
    resolution: str = Field(default="1920x1080", pattern="^(1280x720|1920x1080|3840x2160)$")
    scenes: list[SceneNodeInput] = Field(min_length=1, max_length=64)


class StemVideoUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    title: str | None = Field(default=None, min_length=1, max_length=160)
    fps: int | None = Field(default=None, ge=15, le=60)
    scenes: list[SceneNodeInput] | None = Field(default=None, min_length=1, max_length=64)
    status: str | None = Field(default=None, pattern="^(queued|rendering|completed|failed)$")


class StemVideoResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    title: str
    fps: int
    resolution: str
    scenes: list[dict[str, Any]]
    render_order: list[str]
    total_duration_sec: float
    total_frames: int
    manifest_sha256: str
    created_at: float
    updated_at: float


def _plan_scenes(scenes: list[dict[str, Any]], fps: int) -> tuple[list[str], float, int]:
    scene_ids = [str(s["scene_id"]) for s in scenes]
    edges: list[tuple[str, str]] = []
    for s in scenes:
        for dep in s.get("depends_on", []):
            edges.append((str(dep), str(s["scene_id"])))
    order = validate_dag_kahn(scene_ids, edges)
    total_dur = round(sum(float(s["duration_sec"]) for s in scenes), 3)
    total_frames = int(round(total_dur * fps))
    return order, total_dur, total_frames


class F04StemVideoService:
    def __init__(self, repo: SQLiteR42FeatureRepository | None = None) -> None:
        self.repo = repo or SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
        )

    @staticmethod
    def _to_response(res: StoredResource) -> StemVideoResponse:
        p = res.payload
        return StemVideoResponse(
            resource_id=res.resource_id,
            tenant_id=res.tenant_id,
            actor_id=res.actor_id,
            version=res.version,
            status=res.status,
            title=str(p["title"]),
            fps=int(p["fps"]),
            resolution=str(p["resolution"]),
            scenes=list(p["scenes"]),
            render_order=list(p["render_order"]),
            total_duration_sec=float(p["total_duration_sec"]),
            total_frames=int(p["total_frames"]),
            manifest_sha256=str(p["manifest_sha256"]),
            created_at=res.created_at,
            updated_at=res.updated_at,
        )

    def create_video_job(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: StemVideoCreateRequest,
    ) -> tuple[StemVideoResponse, bool]:
        scene_dicts = [s.model_dump() for s in request.scenes]
        order, total_dur, total_frames = _plan_scenes(scene_dicts, request.fps)
        manifest_sha = compute_sha256_hex(
            {
                "title": request.title,
                "fps": request.fps,
                "resolution": request.resolution,
                "render_order": order,
                "scenes": scene_dicts,
            }
        )
        payload = {
            "title": request.title,
            "fps": request.fps,
            "resolution": request.resolution,
            "scenes": scene_dicts,
            "render_order": order,
            "total_duration_sec": total_dur,
            "total_frames": total_frames,
            "manifest_sha256": manifest_sha,
        }
        units = max(1, total_frames // 30)
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=units,
            cost_micro_usd=units * 250,
            status="queued",
        )
        return self._to_response(res), created

    def list_video_jobs(self, *, tenant_id: str) -> list[StemVideoResponse]:
        return [self._to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get_video_job(self, *, tenant_id: str, resource_id: str) -> StemVideoResponse:
        return self._to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update_video_job(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: StemVideoUpdateRequest,
    ) -> StemVideoResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        scenes = (
            [s.model_dump() for s in request.scenes]
            if request.scenes is not None
            else list(current.payload["scenes"])
        )
        fps = request.fps if request.fps is not None else int(current.payload["fps"])
        title = request.title if request.title is not None else str(current.payload["title"])
        order, total_dur, total_frames = _plan_scenes(scenes, fps)
        updates: dict[str, Any] = {
            "title": title,
            "fps": fps,
            "scenes": scenes,
            "render_order": order,
            "total_duration_sec": total_dur,
            "total_frames": total_frames,
            "manifest_sha256": compute_sha256_hex(
                {
                    "title": title,
                    "fps": fps,
                    "resolution": current.payload["resolution"],
                    "render_order": order,
                    "scenes": scenes,
                }
            ),
        }
        res = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=updates,
            status=request.status,
            units=max(1, len(scenes)),
            cost_micro_usd=max(1, len(scenes)) * 100,
        )
        return self._to_response(res)

    def delete_video_job(
        self, *, tenant_id: str, actor_id: str, resource_id: str
    ) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def get_ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def stream_video_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_DEFAULT_SERVICE: F04StemVideoService | None = None


def get_f04_service() -> F04StemVideoService:
    global _DEFAULT_SERVICE
    if _DEFAULT_SERVICE is None:
        _DEFAULT_SERVICE = F04StemVideoService()
    return _DEFAULT_SERVICE


def reset_f04_service(
    db_path: str | None = None, *, rate_limit_max: int = 120
) -> F04StemVideoService:
    global _DEFAULT_SERVICE
    _DEFAULT_SERVICE = F04StemVideoService(
        SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
            db_path=db_path,
            rate_limit_max=rate_limit_max,
        )
    )
    return _DEFAULT_SERVICE
