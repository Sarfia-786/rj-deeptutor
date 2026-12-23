#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
reports=$(mktemp -d)
trap 'rm -rf -- "$reports"' EXIT
uv lock --check
uvx --from bandit==1.8.6 bandit --quiet -c pyproject.toml -r deeptutor deeptutor_cli core
# Scan exact resolved versions, including transitives, without installing a
# second copy of the project or passing any developer credentials to pip.
uv pip freeze --python "$(command -v python)" > "$reports/installed.txt"
audit_pins() {
  local pins=$1 profile=$2 status=0
  local output="$pins.json"
  uvx --from pip-audit==2.10.1 pip-audit --no-deps --disable-pip --progress-spinner off \
    --requirement "$pins" --format json --output "$output" || status=$?
  if [[ "$status" -gt 1 || ! -s "$output" ]]; then
    echo "pip-audit could not finish the $profile audit" >&2
    exit 1
  fi
  python scripts/ci/advisories.py "$output" "$profile" "$status"
}
audit_pins "$reports/installed.txt" installed
python scripts/ci/dependency_review.py "$reports"
shopt -s nullglob
for profile in added unchanged; do
  for pins in "$reports"/"$profile"-*.txt; do
    audit_pins "$pins" "$profile"
  done
done
