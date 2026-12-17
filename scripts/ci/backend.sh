#!/usr/bin/env bash
set -euo pipefail
: "${DEEPTUTOR_TEST_REDIS_URL:?Start a disposable Redis instance}"
source scripts/ci/settings.sh
(cd packages/chat-engine && npm ci && npm run build)
export COVERAGE_FILE="$DEEPTUTOR_HOME/.coverage"
python -m coverage run --source=deeptutor,deeptutor_cli -m pytest -q -rsf --tb=short --durations=15 --junitxml="$DEEPTUTOR_HOME/backend.xml" tests deeptutor/learning/tests
python scripts/ci/verify.py backend "$DEEPTUTOR_HOME/backend.xml"
python -m coverage json -o "$DEEPTUTOR_HOME/coverage.json"
python scripts/ci/coverage_gate.py "$DEEPTUTOR_HOME/coverage.json"
