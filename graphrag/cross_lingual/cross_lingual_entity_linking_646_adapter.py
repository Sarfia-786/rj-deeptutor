"""Layer 2 canonical adapter for R42-F60 (646-Language Cross-Lingual Entity Linking)."""

from __future__ import annotations

from collections.abc import Iterator
import threading
import time
from typing import Any
import unicodedata
import uuid

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    R42DomainError,
    SQLiteR42FeatureRepository,
    StoredResource,
)

FEATURE_ID = "R42-F60"
STATE_TABLE = "r42_f60_cross_lingual_state"
LEDGER_TABLE = "r42_f60_cross_lingual_usage_ledger"
DOMAIN_TABLE = "r42_f60_entity_links"
EVENT_TYPE = "com.deeptutor.r42.f60.cross_lingual"
SOURCE_URI = "/graphrag/cross-lingual/r42-f60"
SLA_ACCURACY_THRESHOLD = 0.88
TRIGRAM_MIN_SIMILARITY = 0.25
AMBIGUITY_EPSILON = 1e-6


class CanonicalEntityEntry(BaseModel):
    """Canonical entity definition with multilingual aliases and domain context."""

    qid: str = Field(min_length=1, max_length=64)
    canonical_label: str = Field(min_length=1, max_length=256)
    aliases: list[str] = Field(default_factory=list)
    domain_context: list[str] = Field(default_factory=list)


class CrossLingualCreateRequest(BaseModel):
    """Request payload to create a cross-lingual entity linker configuration."""

    linker_name: str = Field(min_length=1, max_length=128)
    supported_locales: list[str] = Field(default_factory=lambda: ["en", "hi", "ar"])
    entities: list[CanonicalEntityEntry] = Field(min_length=1)


class CrossLingualUpdateRequest(BaseModel):
    """Optimistically locked update payload for a cross-lingual entity linker."""

    expected_version: int = Field(ge=1)
    supported_locales: list[str] | None = None
    status: str | None = None


class CrossLingualResponse(BaseModel):
    """Canonical response representation of a stored cross-lingual entity linker."""

    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload_sha256: str
    linker_name: str
    supported_locales: list[str]
    entity_count: int
    created_at: float
    updated_at: float


class EntityMentionInput(BaseModel):
    """A single entity mention to link across locales."""

    surface_form: str = Field(min_length=1, max_length=256)
    locale: str = Field(default="en", min_length=2, max_length=32)
    context_tokens: list[str] = Field(default_factory=list)


class LinkEntitiesRequest(BaseModel):
    """Batch request for cross-lingual entity linking."""

    mentions: list[EntityMentionInput] = Field(min_length=1, max_length=50)


class LinkedEntityResult(BaseModel):
    """Resolution result for a single entity mention."""

    surface_form: str
    locale: str
    canonical_qid: str
    canonical_label: str
    confidence: float
    disambiguated_by_context: bool


class LinkEntitiesResponse(BaseModel):
    """Batch response containing linked mentions and SLA evaluation."""

    resource_id: str
    tenant_id: str
    links: list[LinkedEntityResult]
    link_accuracy_ratio: float
    sla_met: bool
    fallback_used: bool


def _normalize_text(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip().casefold()


def _char_trigrams(value: str) -> set[str]:
    normalized = _normalize_text(value)
    if not normalized:
        return set()
    padded = f"  {normalized}  "
    if len(padded) < 3:
        return {padded}
    return {padded[i : i + 3] for i in range(len(padded) - 2)}


def _trigram_similarity(left: str, right: str) -> float:
    norm_left = _normalize_text(left)
    norm_right = _normalize_text(right)
    if not norm_left or not norm_right:
        return 0.0
    if norm_left == norm_right:
        return 1.0
    grams_left = _char_trigrams(norm_left)
    grams_right = _char_trigrams(norm_right)
    union = grams_left | grams_right
    if not union:
        return 0.0
    return len(grams_left & grams_right) / len(union)


def _to_response(resource: StoredResource) -> CrossLingualResponse:
    payload = resource.payload
    entities = payload.get("entities", [])
    return CrossLingualResponse(
        resource_id=resource.resource_id,
        tenant_id=resource.tenant_id,
        actor_id=resource.actor_id,
        version=resource.version,
        status=resource.status,
        payload_sha256=resource.payload_sha256,
        linker_name=str(payload["linker_name"]),
        supported_locales=list(payload.get("supported_locales", [])),
        entity_count=len(entities) if isinstance(entities, list) else 0,
        created_at=resource.created_at,
        updated_at=resource.updated_at,
    )


class CrossLingualEntityLinkingService:
    """Service adapter implementing R42-F60 cross-lingual entity linking."""

    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
            db_path=db_path,
        )
        self._ensure_links_table()

    def _ensure_links_table(self) -> None:
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {DOMAIN_TABLE} (
                    link_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    surface_form TEXT NOT NULL,
                    locale TEXT NOT NULL,
                    canonical_qid TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    disambiguated_by_context INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL
                )
                """
            )
            self.repo._conn.execute(
                f"""
                CREATE INDEX IF NOT EXISTS idx_r42_f60_links_tenant
                    ON {DOMAIN_TABLE} (tenant_id, resource_id, created_at)
                """
            )
            self.repo._conn.commit()

    def create(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: CrossLingualCreateRequest,
    ) -> tuple[CrossLingualResponse, bool]:
        payload = request.model_dump()
        resource, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=len(request.entities),
            cost_micro_usd=100 * len(request.entities),
        )
        return _to_response(resource), created

    def list_active(self, *, tenant_id: str) -> list[CrossLingualResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> CrossLingualResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: CrossLingualUpdateRequest,
    ) -> CrossLingualResponse:
        payload_updates: dict[str, Any] = {}
        if request.supported_locales is not None:
            payload_updates["supported_locales"] = list(request.supported_locales)
        resource = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=payload_updates,
            status=request.status,
            units=1,
            cost_micro_usd=50,
        )
        return _to_response(resource)

    def soft_delete(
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

    def _match_mention(
        self,
        mention: EntityMentionInput,
        entities: list[dict[str, Any]],
    ) -> tuple[LinkedEntityResult | None, bool]:
        normalized_surface = _normalize_text(mention.surface_form)
        if not normalized_surface:
            return None, False

        candidates: list[tuple[float, dict[str, Any]]] = []
        for entity in entities:
            forms = [str(entity["canonical_label"])] + [
                str(alias) for alias in entity.get("aliases", [])
            ]
            best_score = max(
                (_trigram_similarity(normalized_surface, form) for form in forms),
                default=0.0,
            )
            if best_score >= TRIGRAM_MIN_SIMILARITY:
                candidates.append((best_score, entity))

        if not candidates:
            return None, False

        max_score = max(score for score, _ in candidates)
        top_candidates = [
            (score, entity)
            for score, entity in candidates
            if abs(score - max_score) <= AMBIGUITY_EPSILON
        ]

        disambiguated = False
        fallback_used = False
        chosen_score, chosen_entity = top_candidates[0]

        if len(top_candidates) > 1:
            context_set = {_normalize_text(tok) for tok in mention.context_tokens if tok.strip()}
            best_overlap = -1
            scored_by_context: list[tuple[int, float, dict[str, Any]]] = []
            for score, entity in top_candidates:
                domain_set = {
                    _normalize_text(tok)
                    for tok in entity.get("domain_context", [])
                    if str(tok).strip()
                }
                overlap = len(context_set & domain_set)
                scored_by_context.append((overlap, score, entity))
                if overlap > best_overlap:
                    best_overlap = overlap
            scored_by_context.sort(key=lambda item: (item[0], item[1]), reverse=True)
            chosen_overlap, chosen_score, chosen_entity = scored_by_context[0]
            if chosen_overlap > 0:
                disambiguated = True
                fallback_used = True

        result = LinkedEntityResult(
            surface_form=unicodedata.normalize("NFKC", mention.surface_form).strip(),
            locale=mention.locale,
            canonical_qid=str(chosen_entity["qid"]),
            canonical_label=str(chosen_entity["canonical_label"]),
            confidence=round(float(chosen_score), 4),
            disambiguated_by_context=disambiguated,
        )
        return result, fallback_used

    def link_entities(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: LinkEntitiesRequest,
    ) -> LinkEntitiesResponse:
        resource = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        if resource.status != "active":
            raise R42DomainError(
                409,
                "LINKER_NOT_ACTIVE",
                f"Linker '{resource_id}' is in status '{resource.status}'.",
            )

        entities = list(resource.payload.get("entities", []))
        links: list[LinkedEntityResult] = []
        any_fallback = False

        for mention in request.mentions:
            matched, used_fallback = self._match_mention(mention, entities)
            if used_fallback:
                any_fallback = True
            if matched is not None:
                links.append(matched)

        linked_count = len(links)
        link_accuracy_ratio = round(linked_count / len(request.mentions), 4)
        sla_met = link_accuracy_ratio >= SLA_ACCURACY_THRESHOLD
        now = time.time()

        with self.repo._lock:
            for link in links:
                self.repo._conn.execute(
                    f"""
                    INSERT INTO {DOMAIN_TABLE} (
                        link_id, tenant_id, resource_id, surface_form, locale,
                        canonical_qid, confidence, disambiguated_by_context, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"lnk_{uuid.uuid4().hex}",
                        tenant_id,
                        resource_id,
                        link.surface_form,
                        link.locale,
                        link.canonical_qid,
                        link.confidence,
                        int(link.disambiguated_by_context),
                        now,
                    ),
                )
            self.repo._append_ledger_locked(
                tenant_id=tenant_id,
                actor_id=actor_id,
                resource_id=resource_id,
                operation="link_entities",
                units=len(request.mentions),
                cost_micro_usd=25 * len(request.mentions),
            )
            self.repo._emit_outbox_locked(
                tenant_id=tenant_id,
                resource_id=resource_id,
                action="entities_linked",
                data={
                    "mention_count": len(request.mentions),
                    "linked_count": linked_count,
                    "link_accuracy_ratio": link_accuracy_ratio,
                    "sla_met": sla_met,
                    "fallback_used": any_fallback,
                },
            )
            self.repo._conn.commit()

        return LinkEntitiesResponse(
            resource_id=resource_id,
            tenant_id=tenant_id,
            links=links,
            link_accuracy_ratio=link_accuracy_ratio,
            sla_met=sla_met,
            fallback_used=any_fallback,
        )

    def ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE_LOCK = threading.RLock()
_SERVICE: CrossLingualEntityLinkingService | None = None


def get_f60_service(db_path: str | None = None) -> CrossLingualEntityLinkingService:
    """Return the process-wide R42-F60 service singleton, re-initializing if db_path changes."""
    global _SERVICE
    with _SERVICE_LOCK:
        if _SERVICE is None or (db_path is not None and _SERVICE.repo.db_path != db_path):
            _SERVICE = CrossLingualEntityLinkingService(db_path=db_path)
        return _SERVICE


def reset_f60_service() -> None:
    """Reset the R42-F60 singleton instance (intended for tests)."""
    global _SERVICE
    with _SERVICE_LOCK:
        _SERVICE = None
