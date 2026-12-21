"""R42-F08: LTI 1.3 University & LMS Integration canonical schemas (OWN-08)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class LtiDeploymentCreateRequest(BaseModel):
    issuer: str = Field(min_length=8, max_length=256)
    client_id: str = Field(min_length=3, max_length=128)
    deployment_id: str = Field(min_length=1, max_length=128)
    scopes: list[str] = Field(min_length=1, max_length=32)
    nonce: str = Field(min_length=8, max_length=128)


class LtiDeploymentUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    scopes: list[str] | None = Field(default=None, min_length=1, max_length=32)
    status: str | None = Field(default=None, pattern="^(active|suspended|retired)$")


class LtiDeploymentResponse(BaseModel):
    resource_id: str
    tenant_id: str
    actor_id: str
    version: int
    status: str
    issuer: str
    client_id: str
    deployment_id: str
    scopes: list[str]
    nonce_hmac: str
    audit_checksum: str
    created_at: float
    updated_at: float


class LtiOidcLaunchRequest(BaseModel):
    nonce: str = Field(min_length=8, max_length=128)
    state: str = Field(min_length=4, max_length=128)
    student_sub: str = Field(min_length=1, max_length=128)
    course_id: str = Field(min_length=1, max_length=128)
    target_link_uri: str = Field(min_length=8, max_length=512)
    simulate_lms_outage: bool = False


class LtiOidcLaunchResponse(BaseModel):
    resource_id: str
    tenant_id: str
    client_id: str
    deployment_id: str
    launch_verified: bool
    nonce_hmac: str
    student_sub_sha256: str
    course_id: str
    fallback_used: bool
    latency_ms: float


class LtiGradePassbackRequest(BaseModel):
    lineitem_id: str = Field(min_length=1, max_length=160)
    student_sub: str = Field(min_length=1, max_length=128)
    score_given: float = Field(ge=0.0, le=10000.0)
    score_maximum: float = Field(gt=0.0, le=10000.0)
    activity_progress: str = Field(
        default="Completed",
        pattern="^(Initialized|Started|InProgress|Submitted|Completed)$",
    )


class LtiGradePassbackResponse(BaseModel):
    passback_id: str
    resource_id: str
    tenant_id: str
    lineitem_id: str
    student_sub_sha256: str
    score_given: float
    score_maximum: float
    status: str
    created_at: float


class LtiIsolateRunRequest(BaseModel):
    abi_version: str = Field(default="abi_v2", pattern="^(abi_v1|abi_v2)$")
    requested_capabilities: list[str] = Field(min_length=1, max_length=16)
    cpu_ms_requested: int = Field(default=50, ge=1, le=5000)
    ram_mb_requested: int = Field(default=64, ge=1, le=4096)
    cpu_ms_limit: int = Field(default=500, ge=10, le=2000)
    ram_mb_limit: int = Field(default=256, ge=16, le=1024)
    payload: dict[str, Any] = Field(default_factory=dict)
    simulate_guest_crash: bool = False
    simulate_scheduler_degraded: bool = False


class LtiIsolateRunResponse(BaseModel):
    resource_id: str
    tenant_id: str
    abi_version: str
    lifecycle_hooks: list[str]
    granted_capabilities: list[str]
    cold_start_ms: float
    quota_check_ms: float
    host_process_isolated: bool
    guest_status: str
    fallback_used: bool
    output_checksum: str
