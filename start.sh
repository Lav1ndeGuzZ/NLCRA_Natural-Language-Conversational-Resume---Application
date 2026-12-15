#!/bin/sh
set -e
PY=python3
command -v python3 >/dev/null 2>&1 || PY=python
exec "$PY" -m uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port "${PORT:-8000}" --workers "${WEB_CONCURRENCY:-1}" --proxy-headers --timeout-keep-alive 30
