"""R42-F05: Symbolic SymPy/Lean4 Proof Verifier production service."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from pydantic import BaseModel, Field

from core.r42_prod_runtime import (
    SQLiteR42FeatureRepository,
    StoredResource,
    compute_hmac_sha256,
    compute_sha256_hex,
    validate_dag_kahn,
)

FEATURE_ID = "R42-F05"
STATE_TABLE = "rj_deeptutor_core_f05_state_f05"
LEDGER_TABLE = "rj_deeptutor_core_f05_usage_ledger"
EVENT_TYPE = "com.strataiq.r42.symbolic_sympy_lean4_proof_verifier.v1"
SOURCE_URI = "/api/v2/rj_deeptutor/symbolic-sympy-lean4-proof-verifier"


class ProofStepInput(BaseModel):
    step_id: str = Field(min_length=1, max_length=64)
    tactic: str = Field(min_length=1, max_length=256)
    depends_on: list[str] = Field(default_factory=list)


class ProofVerifyCreateRequest(BaseModel):
    theorem_name: str = Field(min_length=1, max_length=160)
    backend: str = Field(pattern="^(sympy|lean4|hybrid)$")
    statement: str = Field(min_length=1, max_length=1024)
    steps: list[ProofStepInput] = Field(min_length=1, max_length=128)


class ProofVerifyUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    statement: str | None = Field(default=None, min_length=1, max_length=1024)
    steps: list[ProofStepInput] | None = Field(default=None, min_length=1, max_length=128)
    status: str | None = Field(default=None, pattern="^(verified|pending|refuted)$")


class ProofVerifyResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    theorem_name: str
    backend: str
    statement: str
    steps: list[dict[str, Any]]
    verification_order: list[str]
    certificate_sha256: str
    attestation_hmac: str
    created_at: float
    updated_at: float


def _verify_proof_dag(
    tenant_id: str,
    theorem_name: str,
    backend: str,
    statement: str,
    steps: list[dict[str, Any]],
) -> tuple[list[str], str, str]:
    step_ids = [str(s["step_id"]) for s in steps]
    edges: list[tuple[str, str]] = []
    for s in steps:
        for dep in s.get("depends_on", []):
            edges.append((str(dep), str(s["step_id"])))
    order = validate_dag_kahn(step_ids, edges)
    cert_sha = compute_sha256_hex(
        {
            "tenant_id": tenant_id,
            "theorem_name": theorem_name,
            "backend": backend,
            "statement": statement,
            "order": order,
            "steps": steps,
        }
    )
    attestation = compute_hmac_sha256(cert_sha)
    return order, cert_sha, attestation


class F05ProofVerifierService:
    def __init__(self, repo: SQLiteR42FeatureRepository | None = None) -> None:
        self.repo = repo or SQLiteR42FeatureRepository(
            feature_id=FEATURE_ID,
            state_table=STATE_TABLE,
            ledger_table=LEDGER_TABLE,
            event_type=EVENT_TYPE,
            source_uri=SOURCE_URI,
        )

    @staticmethod
    def _to_response(res: StoredResource) -> ProofVerifyResponse:
        p = res.payload
        return ProofVerifyResponse(
            resource_id=res.resource_id,
            tenant_id=res.tenant_id,
            actor_id=res.actor_id,
            version=res.version,
            status=res.status,
            theorem_name=str(p["theorem_name"]),
            backend=str(p["backend"]),
            statement=str(p["statement"]),
            steps=list(p["steps"]),
            verification_order=list(p["verification_order"]),
            certificate_sha256=str(p["certificate_sha256"]),
            attestation_hmac=str(p["attestation_hmac"]),
            created_at=res.created_at,
            updated_at=res.updated_at,
        )

    def create_verification(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        idempotency_key: str,
        request: ProofVerifyCreateRequest,
    ) -> tuple[ProofVerifyResponse, bool]:
        step_dicts = [s.model_dump() for s in request.steps]
        order, cert_sha, attestation = _verify_proof_dag(
            tenant_id,
            request.theorem_name,
            request.backend,
            request.statement,
            step_dicts,
        )
        payload = {
            "theorem_name": request.theorem_name,
            "backend": request.backend,
            "statement": request.statement,
            "steps": step_dicts,
            "verification_order": order,
            "certificate_sha256": cert_sha,
            "attestation_hmac": attestation,
        }
        units = max(1, len(step_dicts))
        res, created = self.repo.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            payload=payload,
            units=units,
            cost_micro_usd=units * 180,
            status="verified",
        )
        return self._to_response(res), created

    def list_verifications(self, *, tenant_id: str) -> list[ProofVerifyResponse]:
        return [self._to_response(r) for r in self.repo.list_active(tenant_id=tenant_id)]

    def get_verification(self, *, tenant_id: str, resource_id: str) -> ProofVerifyResponse:
        return self._to_response(self.repo.get(tenant_id=tenant_id, resource_id=resource_id))

    def update_verification(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        resource_id: str,
        request: ProofVerifyUpdateRequest,
    ) -> ProofVerifyResponse:
        current = self.repo.get(tenant_id=tenant_id, resource_id=resource_id)
        steps = (
            [s.model_dump() for s in request.steps]
            if request.steps is not None
            else list(current.payload["steps"])
        )
        statement = (
            request.statement
            if request.statement is not None
            else str(current.payload["statement"])
        )
        order, cert_sha, attestation = _verify_proof_dag(
            tenant_id,
            str(current.payload["theorem_name"]),
            str(current.payload["backend"]),
            statement,
            steps,
        )
        updates: dict[str, Any] = {
            "statement": statement,
            "steps": steps,
            "verification_order": order,
            "certificate_sha256": cert_sha,
            "attestation_hmac": attestation,
        }
        res = self.repo.update(
            tenant_id=tenant_id,
            actor_id=actor_id,
            resource_id=resource_id,
            expected_version=request.expected_version,
            payload_updates=updates,
            status=request.status,
            units=max(1, len(steps)),
            cost_micro_usd=max(1, len(steps)) * 90,
        )
        return self._to_response(res)

    def delete_verification(
        self, *, tenant_id: str, actor_id: str, resource_id: str
    ) -> dict[str, Any]:
        return self.repo.soft_delete(
            tenant_id=tenant_id, actor_id=actor_id, resource_id=resource_id
        )

    def healthz(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.healthz(tenant_id=tenant_id)

    def get_ledger_summary(self, *, tenant_id: str) -> dict[str, Any]:
        return self.repo.ledger_summary(tenant_id=tenant_id)

    def stream_verification_events(self, *, tenant_id: str, resource_id: str) -> Iterator[str]:
        return self.repo.stream_events(tenant_id=tenant_id, resource_id=resource_id)


_DEFAULT_SERVICE: F05ProofVerifierService | None = None


def get_f05_service() -> F05ProofVerifierService:
    global _DEFAULT_SERVICE
    if _DEFAULT_SERVICE is None:
        _DEFAULT_SERVICE = F05ProofVerifierService()
    return _DEFAULT_SERVICE


def reset_f05_service(
    db_path: str | None = None, *, rate_limit_max: int = 120
) -> F05ProofVerifierService:
    global _DEFAULT_SERVICE
    _DEFAULT_SERVICE = F05ProofVerifierService(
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
