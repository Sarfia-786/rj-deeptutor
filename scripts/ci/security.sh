#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
reports=$(mktemp -d)
trap 'rm -rf -- "$reports"' EXIT
uv lock --check
uvx --from bandit==1.8.6 bandit --quiet -c pyproject.toml -r deeptutor deeptutor_cli
# Scan exact resolved versions, including transitives, without installing a
# second copy of the project or passing any developer credentials to pip.
uv pip freeze --python "$(command -v python)" > "$reports/installed.txt"
uvx --from pip-audit==2.10.1 pip-audit --no-deps --disable-pip --progress-spinner off \
  --requirement "$reports/installed.txt" --format json --output "$reports/python.json" || {
  status=$?
  if [[ "$status" != 1 || ! -s "$reports/python.json" ]]; then exit "$status"; fi
  python scripts/ci/advisories.py "$reports/python.json"
}
for root in web packages/chat-engine apps/desktop deeptutor/agents/video_lesson/remotion; do
  (cd "$root" && npm audit --audit-level=high)
done
