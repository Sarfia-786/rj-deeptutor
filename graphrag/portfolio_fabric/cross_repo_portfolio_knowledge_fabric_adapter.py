"""R42-F56 Cross-Repo Portfolio Knowledge Fabric canonical adapter."""

from __future__ import annotations

from collections.abc import Iterator
import time
from typing import Any
import uuid

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    SQLiteR42FeatureRepository,
    StoredResource,
)

FEATURE_ID = "R42-F56"
STATE_TABLE = "r42_f56_portfolio_fabric_state"
LEDGER_TABLE = "r42_f56_portfolio_fabric_usage_ledger"
DOMAIN_TABLE = "r42_f56_fabric_hops"
ALLOWED_REPOS = frozenset({"R19", "R26", "R32", "R41", "R42"})


class CrossRepoEdge(BaseModel):
    source_repo: str = Field(min_length=2, max_length=16)
    source_entity: str = Field(min_length=1, max_length=128)
    target_repo: str = Field(min_length=2, max_length=16)
    target_entity: str = Field(min_length=1, max_length=128)
    relation: str = Field(min_length=1, max_length=64)
    required_role: str = Field(default="member", min_length=1, max_length=32)


class PortfolioFabricCreateRequest(BaseModel):
    fabric_name: str = Field(min_length=2, max_length=128)
    repos: list[str] = Field(default_factory=lambda: ["R19", "R26", "R32", "R41", "R42"])
    edges: list[CrossRepoEdge] = Field(min_length=1)


class PortfolioFabricUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    repos: list[str] | None = None
    status: str | None = None


class PortfolioFabricResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    payload_sha256: str
    fabric_name: str
    repos: list[str]
    edge_count: int
    created_at: float
    updated_at: float


class FabricHopRequest(BaseModel):
    source_repo: str = Field(min_length=2, max_length=16)
    source_entity: str = Field(min_length=1, max_length=128)
    max_hops: int = Field(default=2, ge=1, le=4)


class FabricHopResponse(BaseModel):
    hop_id: str
    resource_id: str
    tenant_id: str
    source_uri: str
    reachable_uris: list[str]
    schema_clash_resolved: bool
    latency_ms: float
    sla_met: bool
    fallback_used: bool


def _to_uri(repo: str, entity: str) -> str:
    return f"urn:strataiq:{repo.lower()}:entity:{entity.strip().lower()}"


def _to_response(res: StoredResource) -> PortfolioFabricResponse:
    p = res.payload
    return PortfolioFabricResponse(
        resource_id=res.resource_id,
        tenant_id=res.tenant_id,
        actor_id=res.actor_id,
        version=res.version,
        status=res.status,
        payload_sha256=res.payload_sha256,
        fabric_name=str(p["fabric_name"]),
        repos=list(p.get("repos", [])),
        edge_count=len(p.get("edges", [])),
        created_at=res.created_at,
        updated_at=res.updated_at,
    )


class PortfolioFabricService:
    def __init__(self, db_path: str | None = None) -> None:
        self.repo = SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type="com.strataiq.r42.portfolio_fabric.v1",
            source_uri="/r42/f56/portfolio-fabric",
            db_path=db_path,
        )
        self._ensure_domain_table()

    def _ensure_domain_table(self) -> None:
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {DOMAIN_TABLE} (
                    hop_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    source_uri TEXT NOT NULL,
                    target_uri TEXT NOT NULL,
                    repo_namespace TEXT NOT NULL,
                    latency_ms REAL NOT NULL,
                    schema_clash_resolved INTEGER NOT NULL DEFAULT 0,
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
        request: PortfolioFabricCreateRequest,
    ) -> tuple[PortfolioFabricResponse, bool]:
        payload = {
            "fabric_name": request.fabric_name,
            "repos": [r.upper() for r in request.repos],
            "edges": [e.model_dump() for e in request.edges],
        }
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=len(request.edges),
            cost_micro_usd=len(request.edges) * 25,
        )
        return _to_response(res), created

    def list_active(self, *, tenant_id: str) -> list[PortfolioFabricResponse]:
        return [_to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get(self, *, tenant_id: str, resource_id: str) -> PortfolioFabricResponse:
        return _to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: PortfolioFabricUpdateRequest,
    ) -> PortfolioFabricResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        payload = dict(current.payload)
        if request.repos is not None:
            payload["repos"] = [r.upper() for r in request.repos]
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

    def traverse_hop(
        self,
        *,
        tenant_id: str,
        resource_id: str,
        request: FabricHopRequest,
        principal_roles: tuple[str, ...] = ("member",),
    ) -> FabricHopResponse:
        started = time.perf_counter()
        res = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        edges = list(res.payload.get("edges", []))
        role_set = set(principal_roles)

        # Detect schema clash (same bare entity name appearing across multiple repos)
        entity_repos: dict[str, set[str]] = {}
        for e in edges:
            entity_repos.setdefault(str(e["source_entity"]).lower(), set()).add(
                str(e["source_repo"]).upper()
            )
            entity_repos.setdefault(str(e["target_entity"]).lower(), set()).add(
                str(e["target_repo"]).upper()
            )
        schema_clash = any(len(rs) > 1 for rs in entity_repos.values())

        source_uri = _to_uri(request.source_repo, request.source_entity)
        adj: dict[str, list[str]] = {}
        for e in edges:
            if str(e.get("required_role", "member")) not in role_set and "admin" not in role_set:
                continue
            s_uri = _to_uri(str(e["source_repo"]), str(e["source_entity"]))
            t_uri = _to_uri(str(e["target_repo"]), str(e["target_entity"]))
            adj.setdefault(s_uri, []).append(t_uri)

        visited: set[str] = {source_uri}
        frontier = [source_uri]
        reachable: list[str] = []
        for _ in range(request.max_hops):
            nxt: list[str] = []
            for cur in frontier:
                for dst in adj.get(cur, []):
                    if dst not in visited:
                        visited.add(dst)
                        reachable.append(dst)
                        nxt.append(dst)
            frontier = nxt
            if not frontier:
                break

        latency_ms = round((time.perf_counter() - started) * 1000.0, 3)
        hop_id = f"hop_{uuid.uuid4().hex[:16]}"
        target_summary = reachable[0] if reachable else source_uri
        with self.repo._lock:
            self.repo._conn.execute(
                f"""
                INSERT INTO {DOMAIN_TABLE} (
                    hop_id, tenant_id, resource_id, source_uri, target_uri,
                    repo_namespace, latency_ms, schema_clash_resolved, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    hop_id,
                    tenant_id,
                    resource_id,
                    source_uri,
                    target_summary,
                    request.source_repo.upper(),
                    latency_ms,
                    1 if schema_clash else 0,
                    time.time(),
                ),
            )
            self.repo._conn.commit()

        return FabricHopResponse(
            hop_id=hop_id,
            resource_id=resource_id,
            tenant_id=tenant_id,
            source_uri=source_uri,
            reachable_uris=reachable,
            schema_clash_resolved=schema_clash,
            latency_ms=latency_ms,
            sla_met=latency_ms < 120.0,
            fallback_used=schema_clash,
        )

    def ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def stream_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_SERVICE: PortfolioFabricService | None = None


def get_f56_service(db_path: str | None = None) -> PortfolioFabricService:
    global _SERVICE
    if _SERVICE is None or (db_path is not None and _SERVICE.repo.db_path != db_path):
        _SERVICE = PortfolioFabricService(db_path=db_path)
    return _SERVICE


def reset_f56_service() -> None:
    global _SERVICE
    _SERVICE = None
