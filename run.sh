#!/usr/bin/env sh
# PaySentry one-command start for macOS / Linux:  ./run.sh
set -e
cd "$(dirname "$0")"
PY=$(command -v python3 || command -v python)
[ -x .venv/bin/python ] || "$PY" -m venv .venv
.venv/bin/python -m pip install -q -r requirements.txt
( sleep 2; (xdg-open http://localhost:8000 || open http://localhost:8000) >/dev/null 2>&1 ) &
exec .venv/bin/python run_server.py
