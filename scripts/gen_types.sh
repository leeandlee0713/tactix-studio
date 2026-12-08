#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCHEMA_DIR="$REPO_ROOT/shared/schemas"
PY_OUT="$REPO_ROOT/backend/app/models"
TS_OUT="$REPO_ROOT/frontend/src/types"
CODEGEN="${CODEGEN:-$REPO_ROOT/backend/.venv/bin/datamodel-codegen}"

mkdir -p "$PY_OUT"

for pair in \
  "tracking_frame.schema.json:tracking_frame.py:tracking_frame.ts" \
  "tactical_metrics.schema.json:tactical_metrics.py:tactical_metrics.ts" \
  "project_state.schema.json:project_state.py:project_state.ts"
do
  IFS=":" read -r schema py_file ts_file <<< "$pair"
  "$CODEGEN" \
    --input "$SCHEMA_DIR/$schema" \
    --input-file-type jsonschema \
    --output "$PY_OUT/$py_file" \
    --output-model-type pydantic_v2.BaseModel \
    --target-python-version 3.12 \
    --use-standard-collections \
    --use-union-operator \
    --collapse-root-models
  echo "Generated $PY_OUT/$py_file"
done

if [ -x "$REPO_ROOT/frontend/node_modules/.bin/json2ts" ]; then
  mkdir -p "$TS_OUT"
  for pair in \
    "tracking_frame.schema.json:tracking_frame.ts" \
    "tactical_metrics.schema.json:tactical_metrics.ts" \
    "project_state.schema.json:project_state.ts"
  do
    IFS=":" read -r schema ts_file <<< "$pair"
    "$REPO_ROOT/frontend/node_modules/.bin/json2ts" \
      -i "$SCHEMA_DIR/$schema" \
      -o "$TS_OUT/$ts_file" \
      --bannerComment "/* AUTO-GENERATED FROM shared/schemas/$schema — DO NOT EDIT */"
    echo "Generated $TS_OUT/$ts_file"
  done
fi
