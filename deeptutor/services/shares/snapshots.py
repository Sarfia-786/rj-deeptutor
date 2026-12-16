"""Publish only reviewed study text. Ownership and source identifiers stay private."""

from contextlib import closing, contextmanager
from hashlib import sha256
from html.parser import HTMLParser
import re
import secrets
import sqlite3
import time
from typing import Literal

from markdown_it import MarkdownIt
from pydantic import BaseModel, field_validator

from deeptutor.core.errors import AccessError
from deeptutor.multi_user import paths
from deeptutor.multi_user.context import get_current_user
from deeptutor.multi_user.learning_access import assert_learning_surface
from deeptutor.services.exports.sources import Source, read_guide
from deeptutor.services.workspace.context import current_workspace_id


class Section(BaseModel):
    heading: str
    body: str

    @field_validator("heading", "body")
    @classmethod
    def redact_fields(cls, value: str) -> str:
        return _redact(value)


class Snapshot(BaseModel):
    kind: Literal["Notebook", "Study guide"]
    title: str
    description: str
    sections: list[Section]

    @field_validator("title", "description")
    @classmethod
    def redact_fields(cls, value: str) -> str:
        # Apply current credential rules to stored plain text on read as well.
        return _redact(value)


_HIDDEN_STYLE = re.compile(
    r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*(?:hidden|collapse)|"
    r"content-visibility\s*:\s*hidden|opacity\s*:\s*(?:0+(?:\.0*)?|\.0+)%?)"
    r"\s*(?:!\s*important\s*)?(?:;|$)",
    re.I,
)


def _hidden(attrs):
    if "hidden" in attrs or (attrs.get("aria-hidden") or "").strip().lower() == "true":
        return True
    if set((attrs.get("class") or "").lower().split()) & {
        "hidden",
        "invisible",
        "d-none",
        "sr-only",
    }:
        return True
    style = re.sub(r"/\*.*?\*/", "", attrs.get("style") or "", flags=re.S)
    # Do not guess the result of CSS escapes or a custom property.
    return "\\" in style or "var(" in style.lower() or bool(_HIDDEN_STYLE.search(style))


# Public pages render plain text. Discard markup, link targets, images, hidden
# blocks and common pasted credentials before the owner reviews the snapshot.
class _Text(HTMLParser):
    hidden = {"script", "style", "iframe", "template", "svg", "object", "head"}
    void = {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }

    def __init__(self):
        super().__init__()
        self.parts = []
        self.skipped = []

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag not in self.void and (
            self.skipped
            or tag in self.hidden
            or (tag == "details" and "open" not in attr)
            or _hidden(attr)
        ):
            self.skipped.append(tag)
        if not self.skipped and tag in {"p", "div", "br", "li", "tr", "pre"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.skipped and self.skipped[-1] == tag:
            self.skipped.pop()
        elif not self.skipped and tag in {"p", "div", "li", "tr", "pre"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skipped:
            self.parts.append(data)


_MARKDOWN = MarkdownIt("commonmark", {"html": True})
_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S
)
_CREDENTIAL_LINE = re.compile(
    r"""(?i)(?:\b|(?<=_))(?:authorization|api[-_ ]?keys?|password|client[-_ ]?secret|"""
    r"""(?:(?:access|refresh|auth)[-_ ]?)?token|secret|(?:secret(?:[-_ ]?access)?|private)[-_ ]?key)\b["']?\s*[:=]"""
)
_PRIVATE_TEXT = re.compile(
    r"(?i)\b(?:bearer\s+[\w.=/+\-]+|sk-[\w-]{8,}|(?:sk|rk)_(?:live|test)_[\w]+|whsec_[\w]+|hf_[a-z0-9]{16,}|gh[pousr]_[\w]{10,}|github_pat_[\w]+|eyJ[\w-]+\.[\w-]+\.[\w-]+|[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?:https?|file)://[^\s<>]+)"
)


def public_text(value: str) -> str:
    parser = _Text()
    parser.feed(_MARKDOWN.render(value))
    parser.close()
    return _redact("".join(parser.parts))


def _redact(text: str) -> str:
    text = _PRIVATE_KEY.sub("[redacted]", text)
    text = "\n".join(
        "[redacted]" if _CREDENTIAL_LINE.search(line) else line for line in text.splitlines()
    )
    text = _PRIVATE_TEXT.sub("[redacted]", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


async def preview(source: Source, key: str) -> Snapshot:
    try:
        assert_learning_surface("" if source == "notebooks" else "chat")
    except PermissionError as exc:
        raise AccessError(403, str(exc)) from exc
    guide = await read_guide(source, key)
    if guide is None:
        raise AccessError(404, "Study material not found")
    if (
        len(guide.title)
        + len(guide.description)
        + sum(len(c.front) + len(c.back) for c in guide.cards)
        > 500_000
        or len(guide.cards) > 2000
    ):
        raise AccessError(413, "This source is too large to publish as one study page")
    return Snapshot(
        kind="Notebook" if source == "notebooks" else "Study guide",
        title=public_text(guide.title) or "Study material",
        description=public_text(guide.description),
        sections=[
            Section(heading=public_text(c.front), body=public_text(c.back)) for c in guide.cards
        ],
    )


def fingerprint(snapshot: Snapshot) -> str:
    return sha256(snapshot.model_dump_json().encode()).hexdigest()


@contextmanager
def _db():
    paths.SYSTEM_ROOT.mkdir(parents=True, exist_ok=True)
    with (
        closing(sqlite3.connect(paths.SYSTEM_ROOT / "public-shares.sqlite3", timeout=15)) as db,
        db,
    ):
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS shares (
            token TEXT PRIMARY KEY, owner TEXT NOT NULL, workspace TEXT NOT NULL,
            source TEXT NOT NULL, source_key TEXT NOT NULL, fingerprint TEXT NOT NULL,
            title TEXT NOT NULL, created_at INTEGER NOT NULL, snapshot TEXT NOT NULL,
            UNIQUE(owner,workspace,source,source_key,fingerprint))""")
        yield db


def publish(source: Source, key: str, snapshot: Snapshot, reviewed: str):
    digest = fingerprint(snapshot)
    if digest != reviewed:
        raise AccessError(409, "The source changed. Review the updated preview before publishing.")
    scope = (get_current_user().id, current_workspace_id(), source, key, digest)
    with _db() as db:
        db.execute(
            """INSERT INTO shares(token,owner,workspace,source,source_key,fingerprint,title,created_at,snapshot)
                      VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(owner,workspace,source,source_key,fingerprint) DO NOTHING""",
            (
                secrets.token_urlsafe(32),
                *scope,
                snapshot.title,
                int(time.time()),
                snapshot.model_dump_json(),
            ),
        )
        return dict(
            db.execute(
                """SELECT token,title,created_at FROM shares WHERE owner=? AND workspace=? AND source=? AND source_key=? AND fingerprint=?""",
                scope,
            ).fetchone()
        )


def owned():
    with _db() as db:
        return [
            dict(row)
            for row in db.execute(
                "SELECT token,title,created_at FROM shares WHERE owner=? ORDER BY created_at DESC,token",
                (get_current_user().id,),
            )
        ]


def revoke(token: str):
    with _db() as db:
        if not db.execute(
            "DELETE FROM shares WHERE owner=? AND token=?", (get_current_user().id, token)
        ).rowcount:
            raise AccessError(404, "Share not found")


def public(token: str) -> Snapshot:
    if (
        re.fullmatch(r"[a-zA-Z0-9_-]{43}", token)
        and (paths.SYSTEM_ROOT / "public-shares.sqlite3").is_file()
    ):
        with _db() as db:
            row = db.execute("SELECT snapshot FROM shares WHERE token=?", (token,)).fetchone()
            if row:
                return Snapshot.model_validate_json(row["snapshot"])
    raise AccessError(404, "Share not found")
