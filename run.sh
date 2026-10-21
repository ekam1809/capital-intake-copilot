#!/usr/bin/env bash
# One-shot local setup + run: ./run.sh          (demo, then API on http://localhost:8000/docs)
#                             ./run.sh demo     (demo only)
set -euo pipefail
cd "$(dirname "$0")"

pick_python() {
  for p in "$HOME/.pyenv/versions/3.11.9/bin/python3" python3.13 python3.12 python3.11 python3; do
    if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
      echo "$p"; return
    fi
  done
  echo "Python 3.11+ not found. Install with: brew install python@3.12" >&2; exit 1
}

if [ ! -x .venv/bin/python ]; then
  PY=$(pick_python)
  echo ">> creating .venv with $($PY --version)"
  "$PY" -m venv .venv
fi
source .venv/bin/activate
echo ">> installing dependencies"
python -m pip install -q --upgrade pip
python -m pip install -q -e ".[api,dev]"

echo ">> running offline demo"
python -m app.cli demo --export-dir var/exports

[ "${1:-}" = "demo" ] && exit 0

echo ">> seeding portfolio + starting API at http://localhost:8000/docs (Ctrl+C to stop)"
python -m app.cli report --seed --out var/exports >/dev/null
( sleep 3; open http://localhost:8000/docs 2>/dev/null || true ) &
exec uvicorn app.api.main:app --port 8000
