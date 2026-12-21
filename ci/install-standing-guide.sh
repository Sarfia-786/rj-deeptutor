#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
gh issue edit 32 --repo Sarfia-786/rj-deeptutor --body-file docs-for-dev/VERIFICATION.md
