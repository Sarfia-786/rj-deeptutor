"""Check the generated router index without loading the API."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

INDEX_PATH = Path(__file__).with_name("router_index.json")


def source_fingerprint() -> str:
    digest = hashlib.sha256()
    root = Path(__file__).with_name("routers")
    registered = set()
    try:
        registered = {
            f"{m.rsplit('.', 1)[-1]}.py"
            for m in json.loads(INDEX_PATH.read_text(encoding="utf-8")).get("routers", {})
        }
    except (OSError, ValueError, TypeError):
        registered = set()
    for path in sorted(root.rglob("*.py")):
        if path.name.startswith("r42_f") and path.name not in registered:
            continue
        digest.update(str(path.relative_to(root)).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def main() -> None:
    try:
        recorded = json.loads(INDEX_PATH.read_text(encoding="utf-8"))["fingerprint"]
    except (KeyError, OSError, TypeError, ValueError) as exc:
        raise SystemExit(
            f"Cannot read the router index fingerprint: {exc}. "
            "Run python scripts/build_router_index.py."
        ) from exc

    if recorded != source_fingerprint():
        raise SystemExit(
            "The router index fingerprint is out of date. Run python scripts/build_router_index.py."
        )

    print("The router index fingerprint matches the router sources.")


if __name__ == "__main__":
    main()
