"""R42-F33: Full i18n, RTL & Regional Compliance Pack production adapter.

Provides:
- Tenant-isolated CRUD lifecycle for locale override bundles via SQLiteR42FeatureRepository.
- RTL/LTR text direction detection for Arabic, Hebrew, Persian, and Urdu locales.
- Compile-time ICU `{var}` placeholder extraction and deterministic gzip bundle compilation
  with <15KB SLA verification (`gzip_bytes < 15360`).
- [SES-2] graceful degradation fallback to `en-US` (`ltr`) when i18n compilation is degraded.
- Safe runtime ICU placeholder interpolation.
- Persistent compiled bundle artifacts in `r42_f33_compiled_bundles` and immutable usage
  ledger accounting in `rj_deeptutor_i18n_f33_usage_ledger`.
"""

from __future__ import annotations

from collections.abc import Iterator
import gzip
import re
import sqlite3
import threading
import time
from typing import Any
import uuid

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    R42DomainError,
    SQLiteR42FeatureRepository,
    StoredResource,
    canonical_json,
    compute_sha256_hex,
)

FEATURE_ID = "R42-F33"
STATE_TABLE = "rj_deeptutor_i18n_override_bundles_f33"
LEDGER_TABLE = "rj_deeptutor_i18n_f33_usage_ledger"
COMPILED_BUNDLES_TABLE = "r42_f33_compiled_bundles"
EVENT_TYPE = "com.strataiq.r42.full_i18n_rtl_regional_compliance_pack.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/full-i18n-rtl-regional-compliance-pack"

RTL_PREFIXES: tuple[str, ...] = ("ar", "he", "fa", "ur")
MAX_GZIP_BUNDLE_BYTES = 15360
FALLBACK_LOCALE = "en-US"
FALLBACK_DIRECTION = "ltr"

_ICU_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


def detect_direction(locale: str) -> str:
    """Return 'rtl' for RTL locale prefixes (ar, he, fa, ur), otherwise 'ltr'."""
    normalized = locale.strip().lower()
    if normalized.startswith(RTL_PREFIXES):
        return "rtl"
    return "ltr"


def extract_icu_placeholders(messages: dict[str, str]) -> dict[str, list[str]]:
    """Extract sorted unique `{var}` ICU placeholder names per message key."""
    extracted: dict[str, list[str]] = {}
    for key in sorted(messages):
        matches = _ICU_PLACEHOLDER_RE.findall(messages[key])
        extracted[key] = sorted(set(matches))
    return extracted


class I18nPackCreateRequest(BaseModel):
    """Request payload to create a locale i18n override bundle."""

    locale: str = Field(min_length=2, max_length=16)
    region_policy: str = Field(
        default="GDPR",
        pattern="^(GDPR|DPDP|CCPA|LGPD|GLOBAL)$",
    )
    messages: dict[str, str] = Field(min_length=1)


class I18nPackUpdateRequest(BaseModel):
    """Request payload to update a locale i18n override bundle with optimistic locking."""

    expected_version: int
    messages: dict[str, str] | None = None
    status: str | None = None


class I18nPackResponse(BaseModel):
    """Serialized representation of an i18n override bundle resource."""

    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    locale: str
    direction: str
    region_policy: str
    message_count: int
    config_sha256: str
    created_at: float
    updated_at: float


class BundleCompileRequest(BaseModel):
    """Request options for compiling an i18n bundle."""

    simulate_i18n_degraded: bool = False


class BundleCompileResponse(BaseModel):
    """Compiled gzipped i18n bundle metadata and SLA check."""

    bundle_id: str
    resource_id: str
    tenant_id: str
    locale: str
    direction: str
    region_policy: str
    extracted_placeholders: dict[str, list[str]]
    gzip_bytes: int
    bundle_sha256: str
    fallback_used: bool
    sla_met: bool


class IcuFormatRequest(BaseModel):
    """Request to safely format a localized message key with runtime variables."""

    message_key: str
    variables: dict[str, Any] = Field(default_factory=dict)


class IcuFormatResponse(BaseModel):
    """Formatted localized message output."""

    resource_id: str
    tenant_id: str
    locale: str
    direction: str
    rendered_text: str


def _to_pack_response(resource: StoredResource) -> I18nPackResponse:
    payload = resource.payload
    locale = str(payload.get("locale", FALLBACK_LOCALE))
    direction = str(payload.get("direction", detect_direction(locale)))
    region_policy = str(payload.get("region_policy", "GDPR"))
    messages = payload.get("messages", {})
    message_count = len(messages) if isinstance(messages, dict) else 0
    return I18nPackResponse(
        resource_id=resource.resource_id,
        tenant_id=resource.tenant_id,
        actor_id=resource.actor_id,
        version=resource.version,
        status=resource.status,
        locale=locale,
        direction=direction,
        region_policy=region_policy,
        message_count=message_count,
        config_sha256=resource.payload_sha256,
        created_at=resource.created_at,
        updated_at=resource.updated_at,
    )


class FullI18nRtlRegionalCompliancePackService:
    """Service layer for R42-F33 Full i18n, RTL & Regional Compliance Pack."""

    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
            db_path=db_path,
        )

    def healthz(self, tenant_id: str) -> dict[str, Any]:
        """Return health status and circuit breaker state for the tenant."""
        return self.repo.healthz(tenant_id=tenant_id)

    def get_ledger_summary(self, tenant_id: str) -> dict[str, Any]:
        """Return immutable usage ledger aggregates for the tenant."""
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def create_pack(
        self,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: I18nPackCreateRequest,
    ) -> tuple[I18nPackResponse, bool]:
        """Create an i18n override bundle resource with idempotency protection."""
        direction = detect_direction(request.locale)
        payload: dict[str, Any] = {
            "locale": request.locale,
            "direction": direction,
            "region_policy": request.region_policy,
            "messages": dict(request.messages),
        }
        resource, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=len(request.messages),
            cost_micro_usd=len(request.messages) * 10,
        )
        return _to_pack_response(resource), created

    def list_packs(self, tenant_id: str) -> list[I18nPackResponse]:
        """List all active (non-deleted) i18n override bundles for the tenant."""
        return [_to_pack_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get_pack(self, tenant_id: str, resource_id: str) -> I18nPackResponse:
        """Retrieve a single active i18n override bundle by ID."""
        resource = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        return _to_pack_response(resource)

    def update_pack(
        self,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: I18nPackUpdateRequest,
    ) -> I18nPackResponse:
        """Update messages and/or status on an i18n bundle with optimistic locking."""
        payload_updates: dict[str, Any] = {}
        units = 1
        cost_micro_usd = 10
        if request.messages is not None:
            payload_updates["messages"] = dict(request.messages)
            units = len(request.messages)
            cost_micro_usd = units * 10
        resource = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=payload_updates,
            status=request.status,
            units=units,
            cost_micro_usd=cost_micro_usd,
        )
        return _to_pack_response(resource)

    def delete_pack(
        self,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
    ) -> dict[str, Any]:
        """Soft-delete an i18n override bundle without refunding immutable ledger entries."""
        return self.repo.soft_delete(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
        )

    def compile_bundle(
        self,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: BundleCompileRequest,
    ) -> BundleCompileResponse:
        """Compile a deterministic gzipped i18n bundle, check <15KB SLA, and persist records."""
        resource = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = resource.payload
        region_policy = str(payload.get("region_policy", "GDPR"))
        messages = payload.get("messages", {})
        if not isinstance(messages, dict):
            messages = {}

        if request.simulate_i18n_degraded:
            effective_locale = FALLBACK_LOCALE
            effective_direction = FALLBACK_DIRECTION
            fallback_used = True
        else:
            effective_locale = str(payload.get("locale", FALLBACK_LOCALE))
            effective_direction = detect_direction(effective_locale)
            fallback_used = False

        extracted_placeholders = extract_icu_placeholders(messages)
        bundle_doc = {
            "locale": effective_locale,
            "direction": effective_direction,
            "region_policy": region_policy,
            "messages": messages,
            "extracted_placeholders": extracted_placeholders,
            "fallback_used": fallback_used,
        }
        raw_bytes = canonical_json(bundle_doc).encode("utf-8")
        compressed = gzip.compress(raw_bytes, mtime=0)
        gzip_bytes = len(compressed)
        bundle_sha256 = compute_sha256_hex(compressed)
        sla_met = gzip_bytes < MAX_GZIP_BUNDLE_BYTES

        bundle_id = f"bnd_{uuid.uuid4().hex[:12]}"
        ledger_id = f"ldg_{uuid.uuid4().hex}"
        now = time.time()

        with sqlite3.connect(self.repo.db_path) as conn:
            conn.execute(
                f"""
                INSERT INTO {COMPILED_BUNDLES_TABLE} (
                    bundle_id, tenant_id, resource_id, locale, direction,
                    gzip_bytes, bundle_sha256, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    bundle_id,
                    tenant_id,
                    resource_id,
                    effective_locale,
                    effective_direction,
                    gzip_bytes,
                    bundle_sha256,
                    now,
                ),
            )
            conn.execute(
                f"""
                INSERT INTO {LEDGER_TABLE} (
                    ledger_id, tenant_id, actor_id, resource_id, operation,
                    units, cost_micro_usd, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ledger_id,
                    tenant_id,
                    actor_id,
                    resource_id,
                    "compile_bundle",
                    1,
                    25,
                    now,
                ),
            )
            conn.commit()

        return BundleCompileResponse(
            bundle_id=bundle_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            locale=effective_locale,
            direction=effective_direction,
            region_policy=region_policy,
            extracted_placeholders=extracted_placeholders,
            gzip_bytes=gzip_bytes,
            bundle_sha256=bundle_sha256,
            fallback_used=fallback_used,
            sla_met=sla_met,
        )

    def format_message(
        self,
        tenant_id: str,
        resource_id: str,
        request: IcuFormatRequest,
    ) -> IcuFormatResponse:
        """Safely interpolate `{var}` placeholders for a message key."""
        resource = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = resource.payload
        locale = str(payload.get("locale", FALLBACK_LOCALE))
        direction = detect_direction(locale)
        messages = payload.get("messages", {})
        if not isinstance(messages, dict) or request.message_key not in messages:
            raise R42DomainError(
                404,
                "MESSAGE_KEY_NOT_FOUND",
                f"Message key '{request.message_key}' not found in locale '{locale}'.",
            )

        template = str(messages[request.message_key])

        def _replace(match: re.Match[str]) -> str:
            var_name = match.group(1)
            if var_name in request.variables:
                return str(request.variables[var_name])
            return match.group(0)

        rendered_text = _ICU_PLACEHOLDER_RE.sub(_replace, template)
        return IcuFormatResponse(
            resource_id=resource_id,
            tenant_id=tenant_id,
            locale=locale,
            direction=direction,
            rendered_text=rendered_text,
        )

    def stream_i18n_events(self, tenant_id: str, resource_id: str) -> Iterator[str]:
        """Stream signed CloudEvents 1.0 SSE frames for an i18n bundle resource."""
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_service_lock = threading.RLock()
_service_instance: FullI18nRtlRegionalCompliancePackService | None = None


def get_f33_service(db_path: str | None = None) -> FullI18nRtlRegionalCompliancePackService:
    """Return the singleton R42-F33 service instance, recreating if db_path changes."""
    global _service_instance
    with _service_lock:
        if _service_instance is None or (
            db_path is not None and _service_instance.repo.db_path != db_path
        ):
            _service_instance = FullI18nRtlRegionalCompliancePackService(db_path=db_path)
        return _service_instance


def reset_f33_service() -> None:
    """Reset the singleton R42-F33 service instance (used in tests)."""
    global _service_instance
    with _service_lock:
        _service_instance = None
