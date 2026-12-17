#!/usr/bin/env bash
set -euo pipefail
source scripts/ci/settings.sh
export TIKTOKEN_CACHE_DIR="$DEEPTUTOR_HOME/tiktoken"
export DEEPTUTOR_CL100K_FIXTURE="$TIKTOKEN_CACHE_DIR/cl100k_base.tiktoken"
npm install --ignore-scripts --no-audit --no-fund --prefix "$DEEPTUTOR_HOME/vocab" tiktoken@1.0.22
python scripts/ci/tokenizers.py "$DEEPTUTOR_HOME/vocab/node_modules/tiktoken"
python -m pytest -q -rsf --tb=short --junitxml="$DEEPTUTOR_HOME/integrations.xml" \
  tests/services/rag/test_{graphrag,lightrag}*.py \
  tests/services/partners/test_matrix_delivery_retry.py \
  tests/services/parsing/test_docling_content_list.py \
  tests/services/session/test_token_encoding.py tests/services/test_keypool_pro_gating.py
python scripts/ci/verify.py integrations "$DEEPTUTOR_HOME/integrations.xml"
