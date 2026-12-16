"""Freemium plan catalog, persistent user plan store, and entitlement checks.

Zero-infrastructure monetization foundation for RJ DeepTutor:
- Stores per-user plan records in ``data/system/plans.json`` with atomic writes
  and cooperative writer locking across processes.
- Supports ``free``, ``pro``, and ``team`` tiers with deterministic capability
  and feature entitlement resolution.
- Follows least-privilege degradation: unknown, canceled, or expired plans
  automatically degrade to ``free`` entitlements while administrators remain
  unrestricted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import threading
from typing import Any, Literal

from deeptutor.services.file_io import atomic_write_text, interprocess_file_lock

from .context import get_current_user
from .paths import SYSTEM_ROOT, ensure_system_dirs

PlanTier = Literal["free", "pro", "team"]
PlanStatus = Literal["active", "trialing", "past_due", "canceled"]
PlanSource = Literal["default", "admin", "stripe", "license_key", "referral"]

VALID_PLAN_TIERS: tuple[PlanTier, ...] = ("free", "pro", "team")
VALID_PLAN_STATUSES: frozenset[str] = frozenset({"active", "trialing", "past_due", "canceled"})
VALID_PLAN_SOURCES: frozenset[str] = frozenset(
    {"default", "admin", "stripe", "license_key", "referral"}
)

PLANS_FILE = SYSTEM_ROOT / "plans.json"
_PLANS_LOCK = threading.Lock()


class PlanEntitlementError(PermissionError):
    """Raised when a user lacks plan entitlement for a gated feature or capability."""

    def __init__(
        self,
        message: str,
        *,
        current_tier: PlanTier,
        required_tier: PlanTier,
        feature: str | None = None,
        capability: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = "plan_upgrade_required"
        self.current_tier = current_tier
        self.required_tier = required_tier
        self.feature = feature
        self.capability = capability

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "code": self.code,
            "message": str(self),
            "current_tier": self.current_tier,
            "required_tier": self.required_tier,
            "upgrade_url": "/settings/billing",
        }
        if self.feature is not None:
            payload["feature"] = self.feature
        if self.capability is not None:
            payload["capability"] = self.capability
        return payload


@dataclass(frozen=True, slots=True)
class PlanSpec:
    """Static definition of a subscription tier."""

    tier: PlanTier
    display_name: str
    monthly_price_usd: int
    annual_price_usd: int
    daily_turn_limit: int
    max_knowledge_bases: int
    max_team_seats: int
    allowed_capabilities: tuple[str, ...] | None
    features: dict[str, bool] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tier": self.tier,
            "display_name": self.display_name,
            "monthly_price_usd": self.monthly_price_usd,
            "annual_price_usd": self.annual_price_usd,
            "daily_turn_limit": self.daily_turn_limit,
            "max_knowledge_bases": self.max_knowledge_bases,
            "max_team_seats": self.max_team_seats,
            "allowed_capabilities": (
                list(self.allowed_capabilities) if self.allowed_capabilities is not None else None
            ),
            "features": dict(self.features),
        }


PLAN_CATALOG: dict[PlanTier, PlanSpec] = {
    "free": PlanSpec(
        tier="free",
        display_name="Free",
        monthly_price_usd=0,
        annual_price_usd=0,
        daily_turn_limit=25,
        max_knowledge_bases=2,
        max_team_seats=1,
        allowed_capabilities=("chat", "ask_questions", "immersive_reading", "mastery_path"),
        features={
            "pro_exports": False,
            "team_workspaces": False,
            "byok_keypool": False,
            "offline_license": False,
            "public_shares": True,
            "priority_routing": False,
        },
    ),
    "pro": PlanSpec(
        tier="pro",
        display_name="Pro",
        monthly_price_usd=19,
        annual_price_usd=190,
        daily_turn_limit=500,
        max_knowledge_bases=25,
        max_team_seats=1,
        allowed_capabilities=None,
        features={
            "pro_exports": True,
            "team_workspaces": False,
            "byok_keypool": True,
            "offline_license": True,
            "public_shares": True,
            "priority_routing": True,
        },
    ),
    "team": PlanSpec(
        tier="team",
        display_name="Team",
        monthly_price_usd=49,
        annual_price_usd=490,
        daily_turn_limit=2500,
        max_knowledge_bases=100,
        max_team_seats=10,
        allowed_capabilities=None,
        features={
            "pro_exports": True,
            "team_workspaces": True,
            "byok_keypool": True,
            "offline_license": True,
            "public_shares": True,
            "priority_routing": True,
        },
    ),
}


def normalize_plan_tier(value: str | None, default: PlanTier = "free") -> PlanTier:
    """Return a valid plan tier or degrade to ``default`` (least-privilege)."""
    if isinstance(value, str):
        cleaned = value.strip().lower()
        if cleaned in PLAN_CATALOG:
            return cleaned  # type: ignore[return-value]
    return default


def normalize_plan_status(value: str | None, default: PlanStatus = "active") -> PlanStatus:
    if isinstance(value, str):
        cleaned = value.strip().lower()
        if cleaned in VALID_PLAN_STATUSES:
            return cleaned  # type: ignore[return-value]
    return default


def normalize_plan_source(value: str | None, default: PlanSource = "default") -> PlanSource:
    if isinstance(value, str):
        cleaned = value.strip().lower()
        if cleaned in VALID_PLAN_SOURCES:
            return cleaned  # type: ignore[return-value]
    return default


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso_datetime(value: str | None) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


@dataclass(frozen=True, slots=True)
class UserPlanRecord:
    """Persisted subscription/plan assignment for a single user."""

    user_id: str
    tier: PlanTier = "free"
    status: PlanStatus = "active"
    source: PlanSource = "default"
    updated_at: str = ""
    expires_at: str | None = None
    seat_limit: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def effective_tier(self, *, now: datetime | None = None) -> PlanTier:
        """Return active tier, degrading canceled/past-due/expired records to ``free``."""
        if self.tier == "free":
            return "free"
        if self.status not in {"active", "trialing"}:
            return "free"
        if self.expires_at is not None:
            expiry = _parse_iso_datetime(self.expires_at)
            if expiry is None or (now or datetime.now(timezone.utc)) >= expiry:
                return "free"
        return self.tier

    def to_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "tier": self.tier,
            "status": self.status,
            "source": self.source,
            "updated_at": self.updated_at,
            "expires_at": self.expires_at,
            "seat_limit": self.seat_limit,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, user_id: str, raw: dict[str, Any]) -> UserPlanRecord:
        seat_raw = raw.get("seat_limit")
        seat_limit = seat_raw if type(seat_raw) is int and seat_raw > 0 else None
        meta_raw = raw.get("metadata")
        metadata = dict(meta_raw) if isinstance(meta_raw, dict) else {}
        expires_raw = raw.get("expires_at")
        # Only a null expiry is a lifetime grant. Never turn a malformed date
        # or an unknown stored status into a perpetual paid subscription.
        expires_at = expires_raw if isinstance(expires_raw, str) else None
        status = normalize_plan_status(raw.get("status"), default="canceled")
        if expires_raw is not None and _parse_iso_datetime(expires_at) is None:
            status = "canceled"
        if seat_raw is not None and seat_limit is None:
            status = "canceled"
        return cls(
            user_id=user_id,
            tier=normalize_plan_tier(raw.get("tier")),
            status=status,
            source=normalize_plan_source(raw.get("source")),
            updated_at=str(raw.get("updated_at") or ""),
            expires_at=expires_at,
            seat_limit=seat_limit,
            metadata=metadata,
        )


def _load_plans_store(*, for_update: bool = False) -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(PLANS_FILE.read_text(encoding="utf-8"))
        users = data.get("users") if isinstance(data, dict) else None
        if not isinstance(users, dict):
            raise ValueError("Invalid plan store.")
        if for_update and any(not isinstance(row, dict) for row in users.values()):
            raise ValueError("Invalid plan record.")
        return {str(k): v for k, v in users.items() if isinstance(v, dict)}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        if for_update:
            raise OSError("Cannot update the existing plan store.") from exc
        return {}


def _save_plans_store(users: dict[str, dict[str, Any]]) -> None:
    ensure_system_dirs()
    PLANS_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1, "users": users}
    atomic_write_text(PLANS_FILE, json.dumps(payload, indent=2, sort_keys=True) + "\n")


def get_plan_spec(tier: str) -> PlanSpec:
    """Return the static :class:`PlanSpec` for ``tier`` (defaults to ``free``)."""
    return PLAN_CATALOG[normalize_plan_tier(tier)]


def list_plan_specs() -> list[dict[str, Any]]:
    """Return all plan specs in ascending tier order."""
    return [PLAN_CATALOG[tier].to_dict() for tier in VALID_PLAN_TIERS]


def get_user_plan(user_id: str) -> UserPlanRecord:
    """Load the persisted plan for ``user_id`` or return the default ``free`` record."""
    with _PLANS_LOCK:
        users = _load_plans_store()
        raw = users.get(user_id)
    if raw is None:
        return UserPlanRecord(user_id=user_id, tier="free", status="active", source="default")
    return UserPlanRecord.from_dict(user_id, raw)


def set_user_plan(
    user_id: str,
    tier: str,
    *,
    status: str = "active",
    source: str = "admin",
    expires_at: str | None = None,
    seat_limit: int | None = None,
    metadata: dict[str, Any] | None = None,
) -> UserPlanRecord:
    """Persist a plan assignment for ``user_id`` and return the saved record."""
    if not user_id or not user_id.strip():
        raise ValueError("user_id must be a non-empty string")
    normalized_tier = normalize_plan_tier(tier)
    if str(tier).strip().lower() not in PLAN_CATALOG:
        raise ValueError(f"Unsupported plan tier: {tier!r}")
    normalized_status = normalize_plan_status(status)
    if str(status).strip().lower() not in VALID_PLAN_STATUSES:
        raise ValueError(f"Unsupported plan status: {status!r}")
    normalized_source = normalize_plan_source(source)
    if str(source).strip().lower() not in VALID_PLAN_SOURCES:
        raise ValueError(f"Unsupported plan source: {source!r}")
    if expires_at is not None and _parse_iso_datetime(expires_at) is None:
        raise ValueError(f"Invalid ISO-8601 expires_at timestamp: {expires_at!r}")
    if seat_limit is not None and (type(seat_limit) is not int or seat_limit < 1):
        raise ValueError("seat_limit must be a positive integer")

    record = UserPlanRecord(
        user_id=user_id.strip(),
        tier=normalized_tier,
        status=normalized_status,
        source=normalized_source,
        updated_at=_utc_now_iso(),
        expires_at=expires_at,
        seat_limit=seat_limit,
        metadata=dict(metadata or {}),
    )
    with _PLANS_LOCK, interprocess_file_lock(PLANS_FILE):
        users = _load_plans_store(for_update=True)
        users[record.user_id] = record.to_dict()
        _save_plans_store(users)
    return record


def minimum_tier_for_feature(feature: str) -> PlanTier:
    """Return the lowest tier that unlocks ``feature`` (defaults to ``pro``)."""
    for tier in VALID_PLAN_TIERS:
        if PLAN_CATALOG[tier].features.get(feature, False):
            return tier
    return "pro"


def minimum_tier_for_capability(capability: str) -> PlanTier:
    """Return the lowest tier that allows ``capability`` (defaults to ``pro``)."""
    for tier in VALID_PLAN_TIERS:
        allowed = PLAN_CATALOG[tier].allowed_capabilities
        if allowed is None or capability in allowed:
            return tier
    return "pro"


def resolve_user_entitlements(
    user_id: str,
    *,
    is_admin: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Resolve effective plan entitlements for ``user_id``."""
    record = get_user_plan(user_id)
    active_tier = record.effective_tier(now=now)
    effective_tier: PlanTier = "team" if is_admin else active_tier
    spec = PLAN_CATALOG[effective_tier]
    max_seats = spec.max_team_seats
    if active_tier == "team" and record.seat_limit is not None:
        max_seats = record.seat_limit
    return {
        "user_id": user_id,
        "is_admin": is_admin,
        "plan": record.to_dict(),
        "effective_tier": effective_tier,
        "display_name": spec.display_name,
        "limits": {
            "daily_turn_limit": spec.daily_turn_limit,
            "max_knowledge_bases": spec.max_knowledge_bases,
            "max_team_seats": max_seats,
        },
        "allowed_capabilities": (
            list(spec.allowed_capabilities) if spec.allowed_capabilities is not None else None
        ),
        "features": dict(spec.features),
    }


def resolve_current_user_entitlements(*, now: datetime | None = None) -> dict[str, Any]:
    """Resolve effective plan entitlements for the active request's user."""
    user = get_current_user()
    return resolve_user_entitlements(user.id, is_admin=user.is_admin, now=now)


def has_feature_entitlement(
    feature: str,
    *,
    user_id: str | None = None,
    now: datetime | None = None,
) -> bool:
    """Return True if the target (or current) user is entitled to ``feature``."""
    if user_id is None:
        entitlements = resolve_current_user_entitlements(now=now)
    else:
        entitlements = resolve_user_entitlements(user_id, is_admin=False, now=now)
    return bool(entitlements["features"].get(feature, False))


def is_capability_entitled(
    capability: str,
    *,
    user_id: str | None = None,
    now: datetime | None = None,
) -> bool:
    """Return True if the target (or current) user's plan allows ``capability``."""
    if user_id is None:
        entitlements = resolve_current_user_entitlements(now=now)
    else:
        entitlements = resolve_user_entitlements(user_id, is_admin=False, now=now)
    allowed = entitlements["allowed_capabilities"]
    if allowed is None:
        return True
    return capability in allowed


def require_feature_entitlement(feature: str, *, now: datetime | None = None) -> None:
    """Raise :class:`PlanEntitlementError` if the current user lacks ``feature``."""
    entitlements = resolve_current_user_entitlements(now=now)
    if entitlements["features"].get(feature, False):
        return
    required = minimum_tier_for_feature(feature)
    current = entitlements["effective_tier"]
    raise PlanEntitlementError(
        f"Feature '{feature}' requires the '{required}' plan (current plan: '{current}').",
        current_tier=current,
        required_tier=required,
        feature=feature,
    )


def require_capability_entitlement(capability: str, *, now: datetime | None = None) -> None:
    """Raise :class:`PlanEntitlementError` if the current user's plan blocks ``capability``."""
    entitlements = resolve_current_user_entitlements(now=now)
    allowed = entitlements["allowed_capabilities"]
    if allowed is None or capability in allowed:
        return
    required = minimum_tier_for_capability(capability)
    current = entitlements["effective_tier"]
    raise PlanEntitlementError(
        f"Capability '{capability}' requires the '{required}' plan (current plan: '{current}').",
        current_tier=current,
        required_tier=required,
        capability=capability,
    )


__all__ = [
    "PLAN_CATALOG",
    "PLANS_FILE",
    "PlanEntitlementError",
    "PlanSource",
    "PlanSpec",
    "PlanStatus",
    "PlanTier",
    "UserPlanRecord",
    "VALID_PLAN_SOURCES",
    "VALID_PLAN_STATUSES",
    "VALID_PLAN_TIERS",
    "get_plan_spec",
    "get_user_plan",
    "has_feature_entitlement",
    "is_capability_entitled",
    "list_plan_specs",
    "minimum_tier_for_capability",
    "minimum_tier_for_feature",
    "normalize_plan_source",
    "normalize_plan_status",
    "normalize_plan_tier",
    "require_capability_entitlement",
    "require_feature_entitlement",
    "resolve_current_user_entitlements",
    "resolve_user_entitlements",
    "set_user_plan",
]
