#!/usr/bin/env sh
set -eu

cd "$(dirname "$0")/.."
exec python -m pip install -r requirements/vendored.txt "$@"
