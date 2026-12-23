#!/usr/bin/env bash
set -euo pipefail
: "${DEEPTUTOR_TEST_REDIS_URL:?Start a disposable Redis instance}"
if ! ffmpeg -version >/dev/null 2>&1; then
  echo "FFmpeg is required for MP3 remuxing and playback tests. Install ffmpeg on PATH." >&2
  exit 1
fi
source scripts/ci/settings.sh
(cd packages/chat-engine && npm ci && npm run build)
export COVERAGE_FILE="$DEEPTUTOR_HOME/.coverage"
status=0
python -m coverage run --source=deeptutor,deeptutor_cli,core -m pytest -q -rsf --tb=short --durations=15 --junitxml="$DEEPTUTOR_HOME/backend.xml" tests deeptutor/learning/tests || status=$?
python scripts/ci/verify.py backend "$DEEPTUTOR_HOME/backend.xml"
if [[ "$status" != 0 ]]; then exit "$status"; fi
python -m coverage json -o "$DEEPTUTOR_HOME/coverage.json"
python scripts/ci/coverage_gate.py "$DEEPTUTOR_HOME/coverage.json"
