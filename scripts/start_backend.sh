#!/usr/bin/env bash
# Start the local analysis server (macOS / Linux). Installs it on first run.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BACKEND="$ROOT/backend"
VENV_PY="$BACKEND/.venv/bin/python"

if [ ! -x "$VENV_PY" ]; then
  PY=""
  for c in python3.12 python3.13 python3.11 python3; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then PY="$c"; break; fi
  done
  if [ -z "$PY" ]; then echo "Python 3.11 이상이 필요합니다."; exit 1; fi
  echo "분석 서버 설치 중 (처음 한 번은 몇 분 걸립니다)..."
  "$PY" -m venv "$BACKEND/.venv"
  "$VENV_PY" -m pip install --upgrade pip --quiet
  "$VENV_PY" -m pip install -e "$BACKEND" --quiet
fi

echo "분석 서버 시작: http://127.0.0.1:8000  (Ctrl+C로 멈춤)"
cd "$BACKEND"
exec "$VENV_PY" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
