"""Review the actual lockfiles even when the GitHub dependency graph is unavailable."""

import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tomllib

LOCAL = {
    "deeptutor": {"editable": "."},
    "lightrag-hku": {"directory": "vendor/LightRAG"},
}
NPM_ROOTS = {
    "web",
    "apps/desktop",
    "packages/chat-engine",
    "deeptutor/agents/video_lesson/remotion",
}


def packages(lock):
    registry = set()
    for package in lock["package"]:
        name = package["name"]
        source = package["source"]
        if name in LOCAL and source == LOCAL[name]:
            continue
        if source != {"registry": "https://pypi.org/simple"}:
            raise ValueError(f"Unreviewed Python dependency source for {name!r}")
        version = package["version"]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9._+!-]*", version
        ):
            raise ValueError("Invalid package identifier in uv.lock")
        registry.add((name, version))
    if not registry:
        raise ValueError("No registry dependencies found in uv.lock")
    return registry


def requirements(changed):
    # Multiple Python versions can resolve different versions of the same package.
    # Audit each parallel set without feeding pip conflicting requirements.
    groups = []
    for name, version in sorted(changed):
        for group in groups:
            if name not in group:
                break
        else:
            group = {}
            groups.append(group)
        group[name] = version
    return ["".join(f"{k}=={v}\n" for k, v in group.items()) for group in groups]


def check_npm(lock):
    entries = lock["packages"]
    if not any(entries):
        raise ValueError("No packages in npm lockfile")
    for key, package in entries.items():
        if not key:
            continue
        if not package.get("resolved", "").startswith("https://registry.npmjs.org/"):
            raise ValueError(f"Unexpected registry for {key!r}")
        algorithm, _, digest = package.get("integrity", "").partition("-")
        if algorithm != "sha512" or len(base64.b64decode(digest, validate=True)) != 64:
            raise ValueError(f"Missing SHA-512 integrity for {key!r}")


def main():
    base = os.environ.get("CI_BASE", "origin/main")
    old = tomllib.loads(subprocess.check_output(["git", "show", f"{base}:uv.lock"], text=True))
    current = tomllib.loads(Path("uv.lock").read_text())
    locked = packages(current)
    added = locked - packages(old)
    reports = Path(sys.argv[1])
    # Scan new lock entries with no inherited exceptions. Other locked versions
    # run through the separate optional profile if not already audited at runtime.
    installed = {
        tuple(line.split("==")) for line in (reports / "installed.txt").read_text().splitlines()
    }
    for profile, selections in (("added", added), ("unchanged", locked - added - installed)):
        for index, text in enumerate(requirements(selections)):
            (reports / f"{profile}-{index}.txt").write_text(text)
    print(f"Found {len(added)} new Python package versions across all extras and platforms.")
    paths = subprocess.check_output(["git", "ls-files", "-z", "*package-lock.json"]).split(b"\0")
    roots = {
        Path(os.fsdecode(path)).parent for path in paths if path and not path.startswith(b"vendor/")
    }
    if not {Path(name) for name in NPM_ROOTS} <= roots:
        raise SystemExit("A required npm lockfile is missing")
    for root in sorted(roots):
        print(f"Auditing {root}", flush=True)
        check_npm(json.loads((root / "package-lock.json").read_text()))
        subprocess.run(
            ["npm", "audit", "--audit-level=high", "--registry=https://registry.npmjs.org"],
            cwd=root,
            check=True,
        )


if __name__ == "__main__":
    main()
