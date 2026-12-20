#!/usr/bin/env bash
set -euo pipefail
REPO="${1:-Sarfia-786/rj-deeptutor}"
echo "Applying main branch protection ruleset to ${REPO}..."
gh api --method POST "repos/${REPO}/rulesets" --input ci/main-rules.json
echo "Done."
