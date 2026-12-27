#!/bin/bash
# Starts Mystery Caller and opens it in the browser.
set -e
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo "First start: setting up (about a minute)..."
  python3 -m venv .venv
fi
.venv/bin/python -c "import openpyxl" 2>/dev/null || .venv/bin/pip install --quiet openpyxl
(sleep 1.5; open "http://localhost:${MYSTERY_PORT:-8420}" 2>/dev/null || true) &
exec .venv/bin/python server.py
