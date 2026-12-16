"""Team classrooms, sponsored seats and one-time invites in a local SQLite database."""

from contextlib import closing, contextmanager
from hashlib import sha256
import secrets
import sqlite3
import time
from typing import Literal
from uuid import uuid4

from deeptutor.core.errors import AccessError

from . import paths
from .context import get_current_user
from .identity import get_user_by_id
from .models import LOCAL_ADMIN_ID
from .plans import PlanEntitlementError, require_feature_entitlement, resolve_user_entitlements
from .usage_metering import QuotaExceeded

MemberRole = Literal["instructor", "member"]
SCHEMA = """
CREATE TABLE IF NOT EXISTS classrooms (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, owner TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS members (
  classroom TEXT REFERENCES classrooms ON DELETE CASCADE, account TEXT NOT NULL,
  role TEXT NOT NULL, PRIMARY KEY(classroom, account));
CREATE TABLE IF NOT EXISTS invites (
  id TEXT PRIMARY KEY, classroom TEXT REFERENCES classrooms ON DELETE CASCADE,
  digest TEXT UNIQUE NOT NULL, role TEXT NOT NULL, expires INTEGER NOT NULL,
  accepted_by TEXT, issuer TEXT NOT NULL,
  FOREIGN KEY(classroom, issuer) REFERENCES members(classroom, account) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS shares (
  id TEXT PRIMARY KEY, classroom TEXT NOT NULL, publisher TEXT NOT NULL,
  name TEXT NOT NULL, admin_library INTEGER NOT NULL,
  UNIQUE(classroom, publisher, name),
  FOREIGN KEY(classroom, publisher) REFERENCES members(classroom, account) ON DELETE CASCADE);
"""


@contextmanager
def _db(*, write=False):
    paths.SYSTEM_ROOT.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(paths.SYSTEM_ROOT / "classrooms.sqlite3", timeout=15)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.executescript(SCHEMA)
        with conn:
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn


def _admin(account):
    user = get_current_user()
    if account == user.id:
        return user.is_admin
    if account == LOCAL_ADMIN_ID:
        return True
    record = get_user_by_id(account)
    return bool(record and record[1].get("role") == "admin")


def _limit(owner):
    account = resolve_user_entitlements(owner, is_admin=_admin(owner))
    if not account["features"].get("team_workspaces"):
        raise PlanEntitlementError(
            "The classroom owner needs an active Team plan.",
            feature="team_workspaces",
            current_tier=account["effective_tier"],
            required_tier="team",
        )
    return account["limits"]["max_team_seats"]


def _require_seat(db, owner, account):
    limit = _limit(owner)
    if owner == account:
        return
    # Keep the owner and the earliest enrolled distinct accounts across all
    # sponsored classrooms. Suspended memberships recover when capacity returns.
    seated = db.execute(
        "SELECT 1 FROM (SELECT m.account FROM members m JOIN classrooms c ON c.id=m.classroom "
        "WHERE c.owner=? AND m.account<>? GROUP BY m.account "
        "ORDER BY MIN(m.rowid), m.account LIMIT ?) WHERE account=?",
        (owner, owner, limit - 1, account),
    ).fetchone()
    if not seated:
        raise QuotaExceeded("team_seats", limit, None)


def _access(db, classroom, roles=("owner", "instructor", "member"), *, active=True):
    row = db.execute(
        "SELECT c.*, m.role FROM classrooms c JOIN members m ON c.id=m.classroom WHERE c.id=? AND m.account=?",
        (classroom, get_current_user().id),
    ).fetchone()
    if not row:
        raise AccessError(404, "Classroom not found")
    if row["role"] not in roles:
        raise AccessError(403, "Your classroom role does not allow this action")
    if active:
        _require_seat(db, row["owner"], get_current_user().id)
    return row


def _occupied(db, owner):
    seats = db.execute(
        "SELECT COUNT(DISTINCT account) FROM members JOIN classrooms ON classroom=id WHERE owner=?",
        (owner,),
    ).fetchone()[0]
    reserved = db.execute(
        "SELECT COUNT(*) FROM invites i JOIN classrooms c ON i.classroom=c.id WHERE c.owner=? AND i.accepted_by IS NULL AND i.expires>?",
        (owner, int(time.time())),
    ).fetchone()[0]
    return seats + reserved


def list_classrooms():
    account = get_current_user().id
    with _db() as db:
        rooms = []
        for row in db.execute(
            "SELECT c.*, m.role FROM classrooms c JOIN members m ON c.id=m.classroom WHERE account=? ORDER BY c.name,c.id",
            (account,),
        ):
            if row["owner"] != account:
                try:
                    _require_seat(db, row["owner"], account)
                except (PlanEntitlementError, QuotaExceeded):
                    continue
            rooms.append(dict(row))
        return rooms


def create(name):
    require_feature_entitlement("team_workspaces")
    with _db(write=True) as db:
        key, owner = uuid4().hex, get_current_user().id
        db.execute("INSERT INTO classrooms VALUES(?,?,?)", (key, name, owner))
        db.execute("INSERT INTO members VALUES(?,?, 'owner')", (key, owner))
        return {"id": key, "name": name, "owner": owner, "role": "owner"}


def details(classroom):
    with _db() as db:
        room = _access(db, classroom)
        members = [
            dict(r)
            for r in db.execute(
                "SELECT account,role FROM members WHERE classroom=? ORDER BY role,account",
                (classroom,),
            )
        ]
        shares = [
            dict(r)
            for r in db.execute(
                "SELECT id,name,publisher FROM shares WHERE classroom=? ORDER BY name,id",
                (classroom,),
            )
        ]
        invites = []
        if room["role"] != "member":
            invites = [
                dict(r)
                for r in db.execute(
                    "SELECT id,role,expires FROM invites WHERE classroom=? AND accepted_by IS NULL AND expires>? ORDER BY expires,id",
                    (classroom, int(time.time())),
                )
            ]
        return {
            **dict(room),
            "viewer": get_current_user().id,
            "members": members,
            "shares": shares,
            "invites": invites,
            "seats_used": _occupied(db, room["owner"]),
            "seat_limit": _limit(room["owner"]),
        }


def rename(classroom, name):
    with _db(write=True) as db:
        _access(db, classroom, ("owner",))
        db.execute("UPDATE classrooms SET name=? WHERE id=?", (name, classroom))


def delete(classroom):
    with _db(write=True) as db:
        _access(db, classroom, ("owner",), active=False)
        db.execute("DELETE FROM classrooms WHERE id=?", (classroom,))


def invite(classroom, role: MemberRole):
    with _db(write=True) as db:
        room = _access(
            db, classroom, ("owner",) if role == "instructor" else ("owner", "instructor")
        )
        limit = _limit(room["owner"])
        if _occupied(db, room["owner"]) >= limit:
            raise QuotaExceeded("team_seats", limit, None)
        token, key = secrets.token_urlsafe(32), uuid4().hex
        expires = int(time.time()) + 7 * 86400
        db.execute(
            "INSERT INTO invites(id,classroom,digest,role,expires,issuer) VALUES(?,?,?,?,?,?)",
            (
                key,
                classroom,
                sha256(token.encode()).hexdigest(),
                role,
                expires,
                get_current_user().id,
            ),
        )
        return {
            "id": key,
            "role": role,
            "expires": expires,
            "invite_url": f"/classrooms/join#{token}",
        }


def revoke(classroom, key):
    with _db(write=True) as db:
        room = _access(db, classroom, ("owner", "instructor"), active=False)
        row = db.execute(
            "SELECT role FROM invites WHERE id=? AND classroom=? AND accepted_by IS NULL",
            (key, classroom),
        ).fetchone()
        if not row:
            raise AccessError(404, "Invitation not found")
        if room["role"] == "instructor":
            _require_seat(db, room["owner"], get_current_user().id)
        if room["role"] == "instructor" and row["role"] != "member":
            raise AccessError(403, "Only the owner can manage instructor invitations")
        db.execute("DELETE FROM invites WHERE id=?", (key,))


def accept(token):
    with _db(write=True) as db:
        item = db.execute(
            "SELECT i.*,c.owner FROM invites i JOIN classrooms c ON c.id=i.classroom WHERE i.digest=?",
            (sha256(token.encode()).hexdigest(),),
        ).fetchone()
        if not item:
            raise AccessError(404, "Invitation not found")
        room, account = item["classroom"], get_current_user().id
        limit = _limit(item["owner"])
        existing = db.execute(
            "SELECT role FROM members WHERE classroom=? AND account=?", (room, account)
        ).fetchone()
        if item["accepted_by"] == account and existing:
            _require_seat(db, item["owner"], account)
            return {"id": room, "role": existing["role"]}
        if item["accepted_by"] or item["expires"] <= int(time.time()):
            raise AccessError(410, "Invitation is no longer available")
        if existing:
            raise AccessError(409, "Already a classroom member")
        if _occupied(db, item["owner"]) > limit:
            raise QuotaExceeded("team_seats", limit, None)
        db.execute("INSERT INTO members VALUES(?,?,?)", (room, account, item["role"]))
        db.execute("UPDATE invites SET accepted_by=? WHERE id=?", (account, item["id"]))
        return {"id": room, "role": item["role"]}


def change_role(classroom, account, role: MemberRole):
    with _db(write=True) as db:
        _access(db, classroom, ("owner",))
        if account == get_current_user().id:
            raise AccessError(409, "The classroom owner role is permanent")
        if not db.execute(
            "UPDATE members SET role=? WHERE classroom=? AND account=?", (role, classroom, account)
        ).rowcount:
            raise AccessError(404, "Member not found")
        if role == "member":
            db.execute(
                "DELETE FROM invites WHERE classroom=? AND issuer=? AND accepted_by IS NULL",
                (classroom, account),
            )
            db.execute("DELETE FROM shares WHERE classroom=? AND publisher=?", (classroom, account))


def remove_member(classroom, account):
    with _db(write=True) as db:
        room = _access(db, classroom, active=False)
        target = db.execute(
            "SELECT role FROM members WHERE classroom=? AND account=?", (classroom, account)
        ).fetchone()
        if not target:
            raise AccessError(404, "Member not found")
        if target["role"] == "owner" or (
            account != get_current_user().id
            and room["role"] != "owner"
            and not (room["role"] == "instructor" and target["role"] == "member")
        ):
            raise AccessError(403, "Cannot remove this classroom member")
        if room["role"] == "instructor" and account != get_current_user().id:
            _require_seat(db, room["owner"], get_current_user().id)
        db.execute("DELETE FROM members WHERE classroom=? AND account=?", (classroom, account))


def _kb_root(publisher, admin_library, name):
    from deeptutor.modules.catalog import require_module

    require_module("knowledge")
    from deeptutor.knowledge.manager import KnowledgeBaseManager
    from deeptutor.knowledge.manifest import document_root

    if not name or name.startswith(".") or any(c in name for c in ("/", "\\", "\x00", ":")):
        raise AccessError(404, "Knowledge base not found")
    if bool(admin_library) != _admin(publisher):
        raise AccessError(404, "Knowledge base not found")
    scope = paths.scope_for_user(publisher, is_admin=bool(admin_library))
    base = paths.get_path_service_for_scope(scope).get_knowledge_bases_root().resolve()
    entry = KnowledgeBaseManager(base_dir=str(base)).get_kb_entry(name)
    if entry is None:
        raise AccessError(404, "Knowledge base not found")
    kb = base / name
    root = document_root(kb, entry)
    # Team shares expose only files managed by the publishing account's library.
    if root is None or root != kb / "raw" or root.resolve() != root or not root.is_dir():
        raise AccessError(422, "This knowledge base has no shareable local document library")
    return root


def share(classroom, name):
    with _db(write=True) as db:
        _access(db, classroom, ("owner", "instructor"))
        user = get_current_user()
        _kb_root(user.id, user.is_admin, name)
        db.execute(
            "INSERT INTO shares VALUES(?,?,?,?,?) ON CONFLICT(classroom,publisher,name) DO NOTHING",
            (uuid4().hex, classroom, user.id, name, user.is_admin),
        )
        return dict(
            db.execute(
                "SELECT id,name,publisher FROM shares WHERE classroom=? AND publisher=? AND name=?",
                (classroom, user.id, name),
            ).fetchone()
        )


def unshare(classroom, key):
    with _db(write=True) as db:
        room = _access(db, classroom, ("owner", "instructor"), active=False)
        count = db.execute(
            "DELETE FROM shares WHERE classroom=? AND id=? AND (?='owner' OR publisher=?)",
            (classroom, key, room["role"], get_current_user().id),
        ).rowcount
        if not count:
            raise AccessError(404, "Share not found")


def _shared_root(classroom, key):
    with _db() as db:
        _access(db, classroom)
        row = db.execute(
            "SELECT * FROM shares WHERE classroom=? AND id=?", (classroom, key)
        ).fetchone()
        if not row:
            raise AccessError(404, "Share not found")
        return _kb_root(row["publisher"], row["admin_library"], row["name"])


def documents(classroom, key):
    root = _shared_root(classroom, key)
    from deeptutor.knowledge.manifest import iter_kb_documents

    return [p.relative_to(root).as_posix() for p in iter_kb_documents(root) if p.resolve() == p]


def document(classroom, key, name):
    from pathlib import PurePosixPath

    root = _shared_root(classroom, key)
    rel = PurePosixPath(name)
    if (
        rel.is_absolute()
        or "\x00" in name
        or ":" in name
        or "\\" in name
        or any(s.startswith(".") for s in rel.parts)
    ):
        raise AccessError(404, "Document not found")
    candidate = root / rel
    if (
        not candidate.is_relative_to(root)
        or candidate.resolve() != candidate
        or not candidate.is_file()
    ):
        raise AccessError(404, "Document not found")
    return candidate
