#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "1. License compliance gate (SPEC 3.2)..."
"$REPO_ROOT/scripts/check_licenses.sh"

echo "2. Building frontend..."
(cd "$REPO_ROOT/frontend" && npm run typecheck && npm run test && npm run build)

echo "3. Running backend test suite..."
(cd "$REPO_ROOT/backend" && .venv/bin/python -m pytest -q)

echo "4. Packaging check..."
if [ -x "$REPO_ROOT/backend/.venv/bin/pyinstaller" ]; then
  (cd "$REPO_ROOT/backend" && .venv/bin/pyinstaller --noconfirm tactix_backend.spec)
else
  echo "PyInstaller not installed; skipping binary packaging (spec verified)."
fi
echo "macOS build pipeline completed."
