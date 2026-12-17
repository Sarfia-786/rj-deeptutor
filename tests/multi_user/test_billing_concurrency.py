"""Prove that account limits and idempotency survive independent API workers."""

from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import multiprocessing
import os
from pathlib import Path
import time

import pytest


def _as_user(uid):
    from deeptutor.multi_user.context import set_current_user
    from deeptutor.multi_user.models import CurrentUser, UserScope

    scope = UserScope(
        kind="user", user_id=uid, root=Path(os.environ["DEEPTUTOR_HOME"]) / "data" / "users" / uid
    )
    set_current_user(CurrentUser(id=uid, username=uid, role="user", scope=scope))


def _worker_start(barrier):
    global _barrier
    _barrier = barrier
    from deeptutor.multi_user import paths

    assert paths.SYSTEM_ROOT == Path(os.environ["DEEPTUTOR_HOME"]) / "data" / "system"


def _stripe_request(method, path, *, data=None, idempotency_key=None):
    # One file per POST exposes duplicate charges even across process boundaries.
    from tempfile import NamedTemporaryFile

    root = Path(os.environ["DEEPTUTOR_HOME"])
    if path == "checkout/sessions?customer=cus_fixture&limit=1":
        assert method == "GET"
        if not any(root.glob("sessions-*")):
            return {"data": []}
        return {
            "data": [
                {
                    "id": "cs_fixture",
                    "mode": "subscription",
                    "status": "open",
                    "client_reference_id": "payer",
                    "metadata": {"deeptutor_price": "fixture_pro"},
                    "success_url": "http://localhost/settings/billing",
                    "url": "https://checkout.example.invalid/one",
                }
            ]
        }
    assert method == "POST" and idempotency_key
    assert path in {"customers", "checkout/sessions"}
    time.sleep(0.04)
    with NamedTemporaryFile(dir=root, prefix=path.split("/")[-1] + "-", delete=False):
        pass
    return (
        {"id": "cus_fixture"}
        if path == "customers"
        else {"url": "https://checkout.example.invalid/one"}
    )


def _exercise_accounts(code, rooms):
    from deeptutor.multi_user import referrals, workspaces
    from deeptutor.multi_user import usage_metering as meter
    from deeptutor.services.billing import stripe_client

    _as_user("learner")
    _barrier.wait(timeout=60)
    rewards = [referrals.redeem(code)["reward_turns"] for _ in range(8)]
    _barrier.wait(timeout=60)
    admitted = 0
    for _ in range(25):
        try:
            meter.reserve_turn()
            admitted += 1
        except meter.QuotaExceeded as exc:
            assert exc.status_code == 429 and exc.payload["limit"] == 30

    _as_user("teacher")
    _barrier.wait(timeout=60)
    invites = []
    for index in range(8):
        try:
            invites.append(workspaces.invite(rooms[index % 2], "member")["id"])
        except meter.QuotaExceeded as exc:
            assert exc.status_code == 402 and exc.payload["limit"] == 3

    _as_user("payer")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(stripe_client, "_stripe", _stripe_request)
        _barrier.wait(timeout=60)
        sessions = [stripe_client.checkout("payer", "pro")["url"] for _ in range(6)]
    return os.getpid(), rewards, admitted, invites, sessions


def test_shared_account_updates_across_processes(mu_isolated_root, as_user, monkeypatch):
    from deeptutor.multi_user import plans, referrals, workspaces
    from deeptutor.multi_user import usage_metering as meter

    monkeypatch.setenv("DEEPTUTOR_HOME", str(mu_isolated_root))
    monkeypatch.setenv("DEEPTUTOR_STRIPE_PRO_PRICE_ID", "fixture_pro")
    monkeypatch.setenv("DEEPTUTOR_STRIPE_TEAM_PRICE_ID", "fixture_team")
    monkeypatch.setenv("DEEPTUTOR_STRIPE_APP_URL", "http://localhost")
    with as_user("owner"):
        code = referrals.summary()["code"]
    with as_user("teacher"):
        plans.set_user_plan("teacher", "team", seat_limit=3)
        rooms = [workspaces.create(name)["id"] for name in ("chemistry", "physics")]

    ctx = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(
        max_workers=4, mp_context=ctx, initializer=_worker_start, initargs=(ctx.Barrier(4),)
    ) as pool:
        results = list(pool.map(_exercise_accounts, [code] * 4, [rooms] * 4, timeout=180))
    assert len({pid for pid, *_ in results}) == 4
    assert Counter(n for _, rewards, *_ in results for n in rewards) == {5: 32}
    assert sum(row[2] for row in results) == 30
    invites = [key for row in results for key in row[3]]
    assert len(invites) == len(set(invites)) == 2
    assert Counter(url for row in results for url in row[4]) == {
        "https://checkout.example.invalid/one": 24
    }
    assert len(list(mu_isolated_root.glob("customers-*"))) == 1
    assert len(list(mu_isolated_root.glob("sessions-*"))) == 1
    with as_user("owner"):
        assert referrals.summary()["successful_referrals"] == 1
        assert meter.current_usage()["turns"]["limit"] == 30
    with as_user("learner"):
        assert meter.current_usage()["turns"] == {"used": 30, "limit": 30}
