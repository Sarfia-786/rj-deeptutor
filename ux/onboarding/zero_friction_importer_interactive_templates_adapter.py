from __future__ import annotations

import csv
import io
import json
import re
import threading
import time
from typing import Any, Literal
import uuid

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    R42DomainError,
    SQLiteR42FeatureRepository,
    StoredResource,
    compute_sha256_hex,
)

FEATURE_ID = "R42-F19"
STATE_TABLE = "rj_deeptutor_onboarding_progress_f19"
LEDGER_TABLE = "rj_deeptutor_onboarding_f19_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.zero_friction_importer_interactive_templates.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/zero-friction-importer-interactive-templates"

IMPORT_JOBS_TABLE = "r42_f19_import_jobs"
DEFAULT_TEMPLATE_ID = "stem_syllabus_v1"
PREVIEW_ROW_LIMIT = 20

ONBOARDING_STAGES: tuple[str, ...] = (
    "welcome",
    "source_select",
    "schema_map",
    "dry_run",
    "imported",
)

ALLOWED_STAGE_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "welcome": ("source_select",),
    "source_select": ("schema_map",),
    "schema_map": ("dry_run",),
    "dry_run": ("imported",),
    "imported": (),
}

INTERACTIVE_TEMPLATE_CATALOG: dict[str, dict[str, Any]] = {
    "stem_syllabus_v1": {
        "name": "STEM Syllabus Mastery",
        "modules": [
            "diagnostic_baseline",
            "concept_graph_importer",
            "worked_example_lab",
            "mastery_checkpoint",
        ],
        "starter_rows": [
            {
                "unit": "Unit 1",
                "topic": "Limits and Continuity",
                "difficulty": "foundational",
                "estimated_minutes": 45,
            },
            {
                "unit": "Unit 2",
                "topic": "Derivatives and Chain Rule",
                "difficulty": "intermediate",
                "estimated_minutes": 60,
            },
            {
                "unit": "Unit 3",
                "topic": "Definite Integrals and FTC",
                "difficulty": "advanced",
                "estimated_minutes": 75,
            },
        ],
    },
    "flashcard_deck_v1": {
        "name": "Adaptive Flashcard Deck",
        "modules": [
            "spaced_repetition_scheduler",
            "cloze_card_builder",
            "mnemonic_hints",
            "daily_recall_drill",
        ],
        "starter_rows": [
            {
                "front": "What is the derivative of sin(x)?",
                "back": "cos(x)",
                "tag": "calculus",
                "interval_days": 1,
            },
            {
                "front": "State Newton's Second Law.",
                "back": "F = m * a",
                "tag": "physics",
                "interval_days": 1,
            },
            {
                "front": "What is the pH of pure water at 25C?",
                "back": "7.0",
                "tag": "chemistry",
                "interval_days": 2,
            },
        ],
    },
    "exam_prep_v1": {
        "name": "High-Stakes Exam Prep",
        "modules": [
            "timed_mock_simulator",
            "error_log_classifier",
            "formula_sheet_builder",
            "weak_topic_remediation",
        ],
        "starter_rows": [
            {
                "section": "Quantitative Reasoning",
                "objective": "Algebraic Manipulation",
                "target_accuracy_pct": 85,
                "time_budget_min": 35,
            },
            {
                "section": "Data Interpretation",
                "objective": "Multi-Table Synthesis",
                "target_accuracy_pct": 80,
                "time_budget_min": 30,
            },
            {
                "section": "Analytical Problem Solving",
                "objective": "Proof & Counterexample",
                "target_accuracy_pct": 90,
                "time_budget_min": 40,
            },
        ],
    },
}

_MD_SEPARATOR_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$")
_MD_BULLET_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+(.+?)\s*$")


class OnboardingCreateRequest(BaseModel):
    workspace_name: str = Field(..., min_length=1, max_length=160)
    template_id: str = Field(default=DEFAULT_TEMPLATE_ID, min_length=1, max_length=64)
    initial_stage: str = Field(default="welcome", min_length=1, max_length=32)


class OnboardingUpdateRequest(BaseModel):
    expected_version: int = Field(..., ge=1)
    status: str | None = Field(default=None, max_length=32)


class OnboardingResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    workspace_name: str
    template_id: str
    current_stage: str
    completed_stages: list[str]
    audit_checksum: str
    created_at: float
    updated_at: float


class StageTransitionRequest(BaseModel):
    target_stage: str = Field(..., min_length=1, max_length=32)
    expected_version: int = Field(..., ge=1)


class ImportPreviewRequest(BaseModel):
    source_format: Literal["csv", "json", "markdown"] = Field(default="csv")
    raw_content: str = Field(default="")
    simulate_parser_degraded: bool = Field(default=False)


class ImportPreviewResponse(BaseModel):
    job_id: str
    resource_id: str
    tenant_id: str
    source_format: str
    row_count: int
    duplicate_count: int
    inferred_columns: list[str]
    preview_rows: list[dict[str, Any]]
    fallback_used: bool
    latency_ms: float


class TemplateApplyRequest(BaseModel):
    template_id: str = Field(..., min_length=1, max_length=64)


class TemplateApplyResponse(BaseModel):
    resource_id: str
    tenant_id: str
    template_id: str
    modules: list[str]
    fallback_used: bool


def _infer_columns(rows: list[dict[str, Any]]) -> list[str]:
    columns: list[str] = []
    seen: set[str] = set()
    for row in rows:
        for key in row:
            if key not in seen:
                seen.add(key)
                columns.append(key)
    return columns


def _count_duplicates(rows: list[dict[str, Any]]) -> int:
    seen_hashes: set[str] = set()
    duplicates = 0
    for row in rows:
        canonical = json.dumps(row, sort_keys=True, separators=(",", ":"), default=str)
        digest = compute_sha256_hex(canonical)
        if digest in seen_hashes:
            duplicates += 1
        else:
            seen_hashes.add(digest)
    return duplicates


def _parse_csv_content(raw_content: str) -> tuple[list[str], list[dict[str, Any]]]:
    stripped = raw_content.strip()
    if not stripped:
        raise R42DomainError(400, "EMPTY_IMPORT_CONTENT", "CSV content cannot be empty.")

    reader = csv.DictReader(io.StringIO(stripped))
    if not reader.fieldnames:
        raise R42DomainError(400, "INVALID_CSV_HEADER", "CSV content must include a header row.")

    headers = [h.strip() for h in reader.fieldnames if h is not None and h.strip()]
    if not headers:
        raise R42DomainError(400, "INVALID_CSV_HEADER", "CSV header names cannot be blank.")

    rows: list[dict[str, Any]] = []
    for raw_row in reader:
        cleaned: dict[str, Any] = {}
        for key, value in raw_row.items():
            if key is None:
                continue
            clean_key = key.strip()
            if not clean_key:
                continue
            cleaned[clean_key] = value.strip() if isinstance(value, str) else value
        if any(v not in (None, "") for v in cleaned.values()):
            rows.append(cleaned)

    inferred = headers if headers else _infer_columns(rows)
    return inferred, rows


def _parse_json_content(raw_content: str) -> tuple[list[str], list[dict[str, Any]]]:
    stripped = raw_content.strip()
    if not stripped:
        raise R42DomainError(400, "EMPTY_IMPORT_CONTENT", "JSON content cannot be empty.")

    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise R42DomainError(
            400, "INVALID_JSON_PAYLOAD", f"Malformed JSON payload: {exc.msg}"
        ) from exc

    records: list[Any]
    if isinstance(parsed, list):
        records = parsed
    elif isinstance(parsed, dict):
        nested_list: list[Any] | None = None
        for container_key in ("rows", "items", "records", "data"):
            candidate = parsed.get(container_key)
            if isinstance(candidate, list):
                nested_list = candidate
                break
        records = nested_list if nested_list is not None else [parsed]
    else:
        raise R42DomainError(
            400,
            "UNSUPPORTED_JSON_ROOT",
            "JSON import must be an array of objects or a JSON object.",
        )

    rows: list[dict[str, Any]] = []
    for item in records:
        if isinstance(item, dict):
            rows.append({str(k).strip(): v for k, v in item.items()})
        else:
            rows.append({"value": item})

    return _infer_columns(rows), rows


def _split_md_table_row(line: str) -> list[str]:
    trimmed = line.strip()
    if trimmed.startswith("|"):
        trimmed = trimmed[1:]
    if trimmed.endswith("|"):
        trimmed = trimmed[:-1]
    return [cell.strip() for cell in trimmed.split("|")]


def _parse_markdown_content(raw_content: str) -> tuple[list[str], list[dict[str, Any]]]:
    lines = [line for line in raw_content.splitlines() if line.strip()]
    if not lines:
        raise R42DomainError(400, "EMPTY_IMPORT_CONTENT", "Markdown content cannot be empty.")

    # Attempt Markdown pipe-table extraction first.
    for idx in range(len(lines) - 1):
        if "|" in lines[idx] and _MD_SEPARATOR_RE.match(lines[idx + 1]):
            headers = [h for h in _split_md_table_row(lines[idx]) if h]
            if not headers:
                continue
            table_rows: list[dict[str, Any]] = []
            for data_line in lines[idx + 2 :]:
                if "|" not in data_line:
                    break
                cells = _split_md_table_row(data_line)
                row_obj: dict[str, Any] = {}
                for col_idx, header in enumerate(headers):
                    row_obj[header] = cells[col_idx] if col_idx < len(cells) else ""
                table_rows.append(row_obj)
            return headers, table_rows

    # Fall back to Markdown bullet/numbered list extraction.
    bullet_rows: list[dict[str, Any]] = []
    for line in lines:
        match = _MD_BULLET_RE.match(line)
        if not match:
            continue
        body = match.group(1).strip()
        if "|" in body and ":" in body:
            kv_row: dict[str, Any] = {}
            for segment in body.split("|"):
                if ":" in segment:
                    k, v = segment.split(":", 1)
                    if k.strip():
                        kv_row[k.strip()] = v.strip()
            if kv_row:
                bullet_rows.append(kv_row)
                continue
        if ":" in body:
            key_part, val_part = body.split(":", 1)
            if key_part.strip() and val_part.strip():
                bullet_rows.append({"topic": key_part.strip(), "detail": val_part.strip()})
                continue
        bullet_rows.append({"item": body})

    if not bullet_rows:
        raise R42DomainError(
            400,
            "INVALID_MARKDOWN_FORMAT",
            "Markdown content must contain a pipe table or bullet/numbered list.",
        )

    return _infer_columns(bullet_rows), bullet_rows


class F19OnboardingImporterService:
    """R42-F19 Zero-Friction Importer & Interactive Templates production service."""

    def __init__(self, db_path: str | None = None, *, rate_limit_max: int = 120) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
            db_path=db_path,
            rate_limit_max=rate_limit_max,
        )
        self._init_auxiliary_tables()

    def _init_auxiliary_tables(self) -> None:
        with self.repo._lock:
            conn = self.repo._conn
            conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {IMPORT_JOBS_TABLE} (
                    job_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    source_format TEXT NOT NULL,
                    row_count INTEGER NOT NULL,
                    duplicate_count INTEGER NOT NULL,
                    inferred_columns_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                f"""
                CREATE INDEX IF NOT EXISTS idx_{IMPORT_JOBS_TABLE}_tenant_res
                ON {IMPORT_JOBS_TABLE}(tenant_id, resource_id, created_at DESC)
                """
            )
            conn.commit()

    def _to_response(self, resource: StoredResource) -> OnboardingResponse:
        payload = resource.payload
        return OnboardingResponse(
            resource_id=resource.resource_id,
            tenant_id=resource.tenant_id,
            actor_id=resource.actor_id,
            version=resource.version,
            status=resource.status,
            workspace_name=str(payload.get("workspace_name", "")),
            template_id=str(payload.get("template_id", DEFAULT_TEMPLATE_ID)),
            current_stage=str(payload.get("current_stage", "welcome")),
            completed_stages=list(payload.get("completed_stages", [])),
            audit_checksum=resource.payload_sha256,
            created_at=resource.created_at,
            updated_at=resource.updated_at,
        )

    def create_onboarding(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        request: OnboardingCreateRequest,
        idempotency_key: str,
    ) -> tuple[OnboardingResponse, bool]:
        req = request
        if req.initial_stage not in ONBOARDING_STAGES:
            raise R42DomainError(
                400,
                "INVALID_STAGE_TRANSITION",
                f"Initial stage '{req.initial_stage}' is not valid; expected one of {list(ONBOARDING_STAGES)}.",
            )

        stage_index = ONBOARDING_STAGES.index(req.initial_stage)
        completed_stages = list(ONBOARDING_STAGES[:stage_index])
        template_id = (
            req.template_id
            if req.template_id in INTERACTIVE_TEMPLATE_CATALOG
            else DEFAULT_TEMPLATE_ID
        )
        modules = list(INTERACTIVE_TEMPLATE_CATALOG[template_id]["modules"])

        payload: dict[str, Any] = {
            "workspace_name": req.workspace_name.strip(),
            "template_id": template_id,
            "modules": modules,
            "current_stage": req.initial_stage,
            "completed_stages": completed_stages,
            "last_import_job_id": None,
        }

        resource, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            status="completed" if req.initial_stage == "imported" else "active",
            units=1,
            cost_micro_usd=100,
        )
        return self._to_response(resource), created

    def get_onboarding(self, *, tenant_id: str, resource_id: str) -> OnboardingResponse:
        resource = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        return self._to_response(resource)

    def list_onboardings(
        self,
        *,
        tenant_id: str,
        limit: int = 50,
        offset: int = 0,
    ) -> list[OnboardingResponse]:
        resources = self.repo.list_active(tenant_id=tenant_id)
        return [self._to_response(res) for res in resources]

    def update_onboarding(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: OnboardingUpdateRequest,
    ) -> OnboardingResponse:
        resource = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates={},
            status=request.status,
            units=1,
            cost_micro_usd=50,
        )
        return self._to_response(resource)

    def delete_onboarding(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
    ) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
        )

    def transition_stage(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: StageTransitionRequest,
    ) -> OnboardingResponse:
        req = request
        existing = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        current_stage = str(existing.payload.get("current_stage", "welcome"))
        allowed_targets = ALLOWED_STAGE_TRANSITIONS.get(current_stage, ())

        if req.target_stage not in allowed_targets:
            raise R42DomainError(
                400,
                "INVALID_STAGE_TRANSITION",
                (
                    f"Cannot transition onboarding stage from '{current_stage}' to '{req.target_stage}'. "
                    f"Allowed next stages: {list(allowed_targets)}."
                ),
            )

        completed_stages = list(existing.payload.get("completed_stages", []))
        if current_stage not in completed_stages:
            completed_stages.append(current_stage)

        next_status = "completed" if req.target_stage == "imported" else existing.status
        updated = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=req.expected_version,
            payload_updates={
                "current_stage": req.target_stage,
                "completed_stages": completed_stages,
            },
            status=next_status,
            units=1,
            cost_micro_usd=50,
        )
        return self._to_response(updated)

    def preview_import(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        request: ImportPreviewRequest,
        actor_id: str = "system",
    ) -> ImportPreviewResponse:
        req = request
        started = time.perf_counter()
        existing = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        template_id = str(existing.payload.get("template_id", DEFAULT_TEMPLATE_ID))
        template_spec = INTERACTIVE_TEMPLATE_CATALOG.get(
            template_id,
            INTERACTIVE_TEMPLATE_CATALOG[DEFAULT_TEMPLATE_ID],
        )

        fallback_used = False
        job_status = "preview_ready"

        if req.simulate_parser_degraded:
            # [SES-2] Deterministic starter-template fallback when parser is degraded.
            fallback_used = True
            job_status = "degraded_fallback"
            rows = [dict(row) for row in template_spec["starter_rows"]]
            inferred_columns = _infer_columns(rows)
        else:
            if req.source_format == "csv":
                inferred_columns, rows = _parse_csv_content(req.raw_content)
            elif req.source_format == "json":
                inferred_columns, rows = _parse_json_content(req.raw_content)
            elif req.source_format == "markdown":
                inferred_columns, rows = _parse_markdown_content(req.raw_content)
            else:
                raise R42DomainError(
                    400,
                    "UNSUPPORTED_SOURCE_FORMAT",
                    f"Unsupported source_format '{req.source_format}'.",
                )

        row_count = len(rows)
        duplicate_count = _count_duplicates(rows)
        job_id = f"imp_{uuid.uuid4().hex[:16]}"
        created_at = time.time()

        with self.repo._lock:
            conn = self.repo._conn
            conn.execute(
                f"""
                INSERT INTO {IMPORT_JOBS_TABLE} (
                    job_id,
                    tenant_id,
                    resource_id,
                    source_format,
                    row_count,
                    duplicate_count,
                    inferred_columns_json,
                    status,
                    created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    tenant_id,
                    resource_id,
                    req.source_format,
                    row_count,
                    duplicate_count,
                    json.dumps(inferred_columns, separators=(",", ":")),
                    job_status,
                    created_at,
                ),
            )
            conn.commit()

        self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=existing.version,
            payload_updates={
                "last_import_job_id": job_id,
                "last_source_format": req.source_format,
                "last_row_count": row_count,
                "last_duplicate_count": duplicate_count,
                "last_fallback_used": fallback_used,
            },
            units=1,
            cost_micro_usd=50,
        )

        latency_ms = round((time.perf_counter() - started) * 1000.0, 3)
        return ImportPreviewResponse(
            job_id=job_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            source_format=req.source_format,
            row_count=row_count,
            duplicate_count=duplicate_count,
            inferred_columns=inferred_columns,
            preview_rows=rows[:PREVIEW_ROW_LIMIT],
            fallback_used=fallback_used,
            latency_ms=latency_ms,
        )

    def apply_template(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        request: TemplateApplyRequest,
        actor_id: str = "system",
    ) -> TemplateApplyResponse:
        req = request
        existing = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        if req.template_id in INTERACTIVE_TEMPLATE_CATALOG:
            resolved_template_id = req.template_id
            fallback_used = False
        else:
            resolved_template_id = DEFAULT_TEMPLATE_ID
            fallback_used = True

        modules = list(INTERACTIVE_TEMPLATE_CATALOG[resolved_template_id]["modules"])
        self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=existing.version,
            payload_updates={
                "template_id": resolved_template_id,
                "modules": modules,
                "template_fallback_used": fallback_used,
            },
            units=1,
            cost_micro_usd=50,
        )

        return TemplateApplyResponse(
            resource_id=resource_id,
            tenant_id=tenant_id,
            template_id=resolved_template_id,
            modules=modules,
            fallback_used=fallback_used,
        )

    def get_ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_onboarding_events(self, *, tenant_id: str, resource_id: str) -> Any:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE_LOCK = threading.Lock()
_SERVICE_INSTANCE: F19OnboardingImporterService | None = None


def get_f19_service() -> F19OnboardingImporterService:
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        if _SERVICE_INSTANCE is None:
            _SERVICE_INSTANCE = F19OnboardingImporterService()
        return _SERVICE_INSTANCE


def reset_f19_service(
    db_path: str | None = None,
    *,
    rate_limit_max: int = 120,
) -> F19OnboardingImporterService:
    global _SERVICE_INSTANCE
    with _SERVICE_LOCK:
        _SERVICE_INSTANCE = F19OnboardingImporterService(
            db_path=db_path,
            rate_limit_max=rate_limit_max,
        )
        return _SERVICE_INSTANCE
