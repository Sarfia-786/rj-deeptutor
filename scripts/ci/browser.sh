#!/usr/bin/env bash
# Use the same production build for the reader audit and the authenticated flow.
set -euo pipefail
cd "$(dirname "$0")/../.."
# Keep the existing disabled-catalog assertions in a separate process and database.
if [[ "${1:-}" == accounts ]]; then
  bash scripts/ci/browser.sh domains
fi
run_dir=$(mktemp -d)
api_pid="" web_pid=""
cleanup() {
  for pid in "$api_pid" "$web_pid"; do
    if [[ -n "$pid" ]]; then kill "$pid" 2>/dev/null || true; fi
  done
  wait || true
  rm -rf -- "$run_dir"
}
trap cleanup EXIT
export DEEPTUTOR_HOME="$run_dir" PYTHONPATH="$PWD"
export DEEPTUTOR_ENABLE_REMOTE_HUB=false DEEPTUTOR_CHECK_UPDATES=false
export BACKEND_PORT="${BACKEND_PORT:-8002}" PORT="${PORT:-3782}" HOSTNAME=127.0.0.1
export DEEPTUTOR_API_BASE_URL="http://127.0.0.1:$BACKEND_PORT"
export WEB_BASE_URL="http://127.0.0.1:$PORT"
# Never run the data-mutating browser tests against an already running app.
python - <<'PY'
import os, socket
with socket.socket() as backend, socket.socket() as frontend:
    for key, listener in [('BACKEND_PORT', backend), ('PORT', frontend)]:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(('127.0.0.1', int(os.environ[key])))
        listener.listen()
PY
case "${1:-}" in
  audit)
    export AUTH_ENABLED=false DEEPTUTOR_AUTH_ENABLED=false NEXT_PUBLIC_AUTH_ENABLED=false
    python -m uvicorn deeptutor.api.main:app --host 127.0.0.1 --port "$BACKEND_PORT" >"$run_dir/api.log" 2>&1 &
    api_pid=$!
    ;;
  accounts|domains)
    export AUTH_ENABLED=true DEEPTUTOR_AUTH_ENABLED=true NEXT_PUBLIC_AUTH_ENABLED=true AUTH_COOKIE_SECURE=false
    export DEEPTUTOR_STRIPE_APP_URL="$WEB_BASE_URL"
    export DEEPTUTOR_STRIPE_TEAM_PRICE_ID=fixture_team DEEPTUTOR_STRIPE_PRO_PRICE_ID=fixture_pro
    DEEPTUTOR_STRIPE_WEBHOOK_SECRET=$(openssl rand -hex 32)
    export DEEPTUTOR_STRIPE_WEBHOOK_SECRET
    unset R42_ENABLED_FEATURES
    if [[ "$1" == domains ]]; then
      R42_ENABLED_FEATURES=$(python - <<'PYTHON'
from pathlib import Path
from core.r42_features import FEATURES

installed = {p.stem for p in Path("deeptutor/api/r42_domain").glob("f??.py")}
fixtures = {p.name.split(".")[0] for p in Path("tests/r42_isolated").glob("f??.flow.json")}
if installed != fixtures or not installed:
    raise SystemExit(f"Missing R42 scenario or domain: {installed ^ fixtures}")
ids = ["R42-" + name.upper() for name in sorted(installed)]
if set(ids) - FEATURES.keys():
    raise SystemExit("Unexpected R42 domain")
print(",".join(ids))
PYTHON
)
      export R42_ENABLED_FEATURES R42_PROD_DB_PATH="$run_dir/r42.sqlite" R42_AUTH_DB_PATH="$run_dir/r42-auth.sqlite"
      R42_EVENT_SIGNING_SECRET=$(openssl rand -hex 32)
      R42_AUTH_SECRET=$(openssl rand -hex 32)
      export R42_EVENT_SIGNING_SECRET R42_AUTH_SECRET
    fi
    python scripts/ci/serve_fixture.py >"$run_dir/api.log" 2>&1 &
    api_pid=$!
    ;;
  *) echo "Choose audit, accounts or domains" >&2; exit 2 ;;
esac
node web/.next/standalone/server.js >"$run_dir/web.log" 2>&1 &
web_pid=$!
for _ in {1..60}; do
  if ! kill -0 "$api_pid" "$web_pid" 2>/dev/null; then break; fi
  if curl --max-time 3 -fs "$DEEPTUTOR_API_BASE_URL/health/ready" >/dev/null &&
     curl --max-time 3 -fs "$WEB_BASE_URL/" >/dev/null; then
    ready=true
    break
  fi
  sleep 1
done
if [[ "${ready:-false}" != true ]]; then
  tail -n 35 "$run_dir/api.log" "$run_dir/web.log" >&2
  exit 1
fi
cd web
if [[ "$1" == domains ]]; then
  node scripts/ci-r42.mjs
elif [[ "$1" == accounts ]]; then
  node scripts/ci-accounts.mjs
else
  export PLAYWRIGHT_JSON_OUTPUT_FILE="$run_dir/results.json"
  reporters=list,json
  if [[ "${GITHUB_ACTIONS:-}" == true ]]; then reporters=github,json; fi
  ./node_modules/.bin/playwright test --project ui-audit --project epub-reader-chromium \
    --workers=2 --forbid-only --retries=0 --reporter="$reporters"
  python - "$PLAYWRIGHT_JSON_OUTPUT_FILE" <<'PY'
import json, sys
report = json.load(open(sys.argv[1]))
def tests(suite):
    for spec in suite.get("specs", []):
        yield from spec["tests"]
    for child in suite.get("suites", []):
        yield from tests(child)
cases = list(tests(report))
if {case["projectName"] for case in cases} != {"ui-audit", "epub-reader-chromium"}:
    raise SystemExit("Both UI and EPUB cases must run")
if any(case["status"] != "expected" or case["expectedStatus"] != "passed" for case in cases):
    raise SystemExit("Unexpected, skipped or flaky browser case")
PY
fi
