#!/usr/bin/env bash
set -euo pipefail
REPO="${1:-Sarfia-786/rj-deeptutor}"
echo "Publishing standing governance guide issue to ${REPO}..."
gh issue create --repo "${REPO}" \
  --title "Standing Engineering Governance & 4-Layer Verification Gate" \
  --body-file ci/standing-guide-issue.md
echo "Done."
