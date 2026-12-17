#!/usr/bin/env bash
# Source this from the repository root in a disposable CI environment.
set -eu
: "${DEEPTUTOR_HOME:?Set DEEPTUTOR_HOME to a new, disposable directory}"
settings="$DEEPTUTOR_HOME/data/user/settings"
mkdir -p "$settings"
if [[ -e "$settings/main.yaml" || -e "$settings/model_catalog.json" ]]; then
  echo "Refusing to overwrite existing application settings." >&2
  exit 1
fi
printf 'system:\n  language: en\nlogging:\n  level: WARNING\n' > "$settings/main.yaml"
cp tests/fixtures/ci_model_catalog.json "$settings/model_catalog.json"
