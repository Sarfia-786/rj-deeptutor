#!/usr/bin/env python3
"""Check the standalone source snapshot before publication."""

from pathlib import Path
import subprocess
import tomllib

ROOT = Path(__file__).resolve().parents[1]
LFS_HEADER = b"version " + b"https://git-lfs.github.com/spec/v1"
CHECKOUT_PATH = b"/workspace/" + b"rj-deeptutor"
MAX_FILE_BYTES = 100_000_000


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args], cwd=ROOT)


def main() -> None:
    problems = []
    for item in git("ls-files", "--stage", "-z").split(b"\0"):
        if not item:
            continue
        info, name = item.split(b"\t", 1)
        path = ROOT / name.decode()
        relative = path.relative_to(ROOT)
        if info.startswith(b"160000 ") or relative.name == ".gitmodules":
            problems.append(f"{relative}: nested repository")
            continue
        if path.is_symlink():
            continue
        if path.stat().st_size > MAX_FILE_BYTES:
            problems.append(f"{relative}: exceeds GitHub's file size limit")
            continue
        contents = path.read_bytes()
        if contents.startswith(LFS_HEADER):
            problems.append(f"{relative}: unresolved Git LFS pointer")
        if CHECKOUT_PATH in contents:
            problems.append(f"{relative}: absolute checkout path")
        if relative.parts[0] == "web" and path.suffix in {".ts", ".tsx", ".json"}:
            if b"modelgo.ai" in contents.lower():
                problems.append(f"{relative}: ModelGo sponsor URL")
            if b"eduhub.deeptutor.info" in contents.lower() or b"clawhub.ai" in contents.lower():
                problems.append(f"{relative}: direct browser request to a skill hub")

    if git("lfs", "ls-files", "-n").strip():
        problems.append("The standalone snapshot unexpectedly contains Git LFS objects.")

    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    vendored = project["tool"]["uv"]["sources"]["lightrag-hku"]["path"]
    if vendored != "vendor/LightRAG" or not (ROOT / vendored / "LICENSE").is_file():
        problems.append("LightRAG must be present as a relative, licensed checkout dependency.")

    updater = (ROOT / "deeptutor/services/app_update.py").read_text()
    if "api.github.com/repos/HKUDS/" in updater or "github.com/HKUDS/" in updater:
        problems.append("The update checker points to the upstream repository.")

    if problems:
        raise SystemExit("\n".join(problems))
    print("Standalone source checks passed.")


if __name__ == "__main__":
    main()
