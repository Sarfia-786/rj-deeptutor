"""One referral per new learner, settled in the same local ledger as tutor turns."""

from base64 import b32encode
from contextlib import contextmanager
from hashlib import sha256

from deeptutor.core.errors import AccessError

from . import usage_metering
from .context import get_current_user

REWARD_TURNS = 5


@contextmanager
def _transaction():
    with usage_metering.usage_ledger() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS referral_codes (
            account TEXT PRIMARY KEY, code TEXT UNIQUE NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS referral_redemptions (
            learner TEXT PRIMARY KEY, sponsor TEXT NOT NULL, day TEXT NOT NULL,
            reset_at TEXT NOT NULL, turns INTEGER NOT NULL, CHECK (learner <> sponsor))""")
        db.execute("CREATE INDEX IF NOT EXISTS referral_sponsors ON referral_redemptions(sponsor)")
        yield db


def _new_learner(db, account: str) -> bool:
    # A successful sponsor cannot come back as a newcomer in a circular referral chain.
    return not db.execute(
        """SELECT 1 FROM usage WHERE user_id=? AND resource='turns' AND used>0
           UNION ALL SELECT 1 FROM referral_redemptions WHERE sponsor=? LIMIT 1""",
        (account, account),
    ).fetchone()


def _receipt(row):
    return {"reward_turns": row[0], "reset_at": row[1]}


def summary() -> dict:
    account = get_current_user().id
    digest = sha256(("deeptutor/referral/v1/" + account).encode()).digest()
    code = b32encode(digest).decode("ascii")[:20]
    with _transaction() as db:
        db.execute(
            "INSERT INTO referral_codes VALUES (?,?) ON CONFLICT(account) DO NOTHING",
            (account, code),
        )
        code = db.execute("SELECT code FROM referral_codes WHERE account=?", (account,)).fetchone()[
            0
        ]
        prior = db.execute(
            "SELECT turns,reset_at FROM referral_redemptions WHERE learner=?", (account,)
        ).fetchone()
        invited = db.execute(
            "SELECT COUNT(*) FROM referral_redemptions WHERE sponsor=?", (account,)
        ).fetchone()[0]
        day, _ = usage_metering.utc_usage_window()
        bonus = db.execute(
            "SELECT used FROM usage WHERE user_id=? AND day=? AND resource=?",
            (account, day, usage_metering.REFERRAL_BONUS),
        ).fetchone()
        return {
            "code": code,
            "reward_turns": REWARD_TURNS,
            "successful_referrals": invited,
            "bonus_turns_today": bonus[0] if bonus else 0,
            "can_redeem": prior is None and _new_learner(db, account),
            "redemption": _receipt(prior) if prior else None,
        }


def redeem(code: str) -> dict:
    account = get_current_user().id
    with _transaction() as db:
        owner = db.execute(
            "SELECT account FROM referral_codes WHERE code=?", (code.strip().upper(),)
        ).fetchone()
        if not owner:
            raise AccessError(404, "Referral code not found")
        sponsor = owner[0]
        if sponsor == account:
            raise AccessError(400, "You cannot redeem your own referral code")
        prior = db.execute(
            "SELECT turns,reset_at,sponsor FROM referral_redemptions WHERE learner=?", (account,)
        ).fetchone()
        if prior:
            if prior[2] != sponsor:
                raise AccessError(409, "This account has already redeemed another code")
            return _receipt(prior)
        if not _new_learner(db, account):
            raise AccessError(409, "Redeem before your first tutor turn or successful invitation")
        day, reset = usage_metering.utc_usage_window()
        db.execute(
            "INSERT INTO referral_redemptions VALUES (?,?,?,?,?)",
            (account, sponsor, day, reset, REWARD_TURNS),
        )
        db.executemany(
            """INSERT INTO usage(user_id,day,resource,used) VALUES (?,?,?,?)
               ON CONFLICT(user_id,day,resource) DO UPDATE SET used=used+excluded.used""",
            [
                (user, day, usage_metering.REFERRAL_BONUS, REWARD_TURNS)
                for user in (sponsor, account)
            ],
        )
        return _receipt((REWARD_TURNS, reset))
