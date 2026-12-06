#!/usr/bin/env bash
# Energy360 Sentinel - macOS/Linux start (first run installs dependencies)
set -e
cd "$(dirname "$0")"
[ -d .venv ] || { python3 -m venv .venv && .venv/bin/pip install -r requirements.txt; }
[ -d web/dist ] || (cd web && npm install && npm run build)
( sleep 2 && (open http://127.0.0.1:8360 2>/dev/null || xdg-open http://127.0.0.1:8360 2>/dev/null || true) ) &
exec .venv/bin/python -m uvicorn api.app:app --host 127.0.0.1 --port 8360
