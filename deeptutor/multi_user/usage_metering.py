"""Account usage and atomic quota admission, shared by HTTP, WS and local calls."""

from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import sqlite3

from deeptutor.core.errors import AccessError
from deeptutor.multi_user import paths
from deeptutor.multi_user.context import get_current_user
from deeptutor.multi_user.plans import (
    require_feature_entitlement,
    resolve_current_user_entitlements,
)
from deeptutor.services.file_io import interprocess_file_lock

REFERRAL_BONUS = "referral_bonus_turns"


class QuotaExceeded(AccessError):
    def __init__(self, resource: str, limit: int, reset_at: str | None):
        super().__init__(429 if reset_at else 402, f"The {resource} limit has been reached.")
        self.payload = {
            "code": "quota_exceeded",
            "message": self.detail,
            "resource": resource,
            "limit": limit,
            "reset_at": reset_at,
            "upgrade_url": "/settings/billing",
        }


def utc_usage_window():
    today = datetime.now(timezone.utc).date()
    tomorrow = today + timedelta(days=1)
    return today.isoformat(), f"{tomorrow.isoformat()}T00:00:00Z"


@contextmanager
def usage_ledger():
    paths.SYSTEM_ROOT.mkdir(parents=True, exist_ok=True)
    with (
        closing(sqlite3.connect(paths.SYSTEM_ROOT / "billing-usage.sqlite3", timeout=15)) as db,
        db,
    ):
        db.execute(
            "CREATE TABLE IF NOT EXISTS usage (user_id TEXT, day TEXT, resource TEXT, "
            "used INTEGER NOT NULL, PRIMARY KEY(user_id, day, resource))"
        )
        yield db


def _charge(resource, limit):
    user = get_current_user()
    with usage_ledger() as db:
        db.execute("BEGIN IMMEDIATE")
        day, reset = utc_usage_window()
        key = (user.id, day, resource)
        db.execute("INSERT OR IGNORE INTO usage VALUES (?, ?, ?, 0)", key)
        if resource == "turns" and limit is not None:
            bonus = db.execute(
                "SELECT used FROM usage WHERE user_id=? AND day=? AND resource=?",
                (user.id, day, REFERRAL_BONUS),
            ).fetchone()
            if bonus:
                limit += bonus[0]
        updated = db.execute(
            "UPDATE usage SET used = used + 1 WHERE user_id=? AND day=? "
            "AND resource=? AND (? IS NULL OR used < ?)",
            (*key, limit, limit),
        )
        if updated.rowcount != 1:
            raise QuotaExceeded(resource, limit, reset)
    return key


def reserve_turn():
    ent = resolve_current_user_entitlements()
    return _charge("turns", None if ent["is_admin"] else ent["limits"]["daily_turn_limit"])


def refund_turn(receipt) -> None:
    if receipt is not None:
        with usage_ledger() as db:
            db.execute(
                "UPDATE usage SET used = used - 1 WHERE user_id=? AND day=? "
                "AND resource=? AND used > 0",
                receipt,
            )


def record_pro_export() -> None:
    """Call after producing a successful premium download, before returning it."""
    require_feature_entitlement("pro_exports")
    _charge("pro_exports", None)


def owned_knowledge_base_count():
    from deeptutor.modules.catalog import module_enabled

    if not module_enabled("knowledge"):
        return 0
    from deeptutor.services.workspace.knowledge import knowledge_catalog

    return sum(not item.get("assigned", False) for item in knowledge_catalog(include_archived=True))


@contextmanager
def knowledge_base_slot():
    """Serialize the count and synchronous catalogue insertion across workers."""
    if get_current_user().is_admin:
        yield
        return
    path = paths.get_account_path_service().workspace_root / "billing-kb"
    with interprocess_file_lock(path):
        limit = resolve_current_user_entitlements()["limits"]["max_knowledge_bases"]
        if owned_knowledge_base_count() >= limit:
            raise QuotaExceeded("knowledge_bases", limit, None)
        yield


def current_usage():
    ent = resolve_current_user_entitlements()
    day, reset = utc_usage_window()
    with usage_ledger() as db:
        values = dict(
            db.execute(
                "SELECT resource, used FROM usage WHERE user_id=? AND day=?", (ent["user_id"], day)
            )
        )
    limits = ent["limits"]
    return {
        "effective_tier": ent["effective_tier"],
        "reset_at": reset,
        "turns": {
            "used": values.get("turns", 0),
            "limit": None
            if ent["is_admin"]
            else limits["daily_turn_limit"] + values.get(REFERRAL_BONUS, 0),
        },
        "knowledge_bases": {
            "used": owned_knowledge_base_count(),
            "limit": None if ent["is_admin"] else limits["max_knowledge_bases"],
        },
        "pro_exports": {
            "used": values.get("pro_exports", 0),
            "limit": None if ent["features"]["pro_exports"] else 0,
        },
    }
