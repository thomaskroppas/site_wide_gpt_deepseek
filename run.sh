#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
if [ ! -f .env ]; then
  python3 - <<'PY'
import secrets
from pathlib import Path
lines=Path(".env.example").read_text().splitlines()
with open(".env","x") as f:
    for line in lines:
        if line.startswith(("SECRET_KEY=","ADMIN_PASSWORD=")):
            line=line.split("=")[0]+"="+secrets.token_urlsafe(32)
        print(line,file=f)
PY
  echo "Создан локальный .env с правами владельца."
fi
set -a
. ./.env
set +a
export APP_ENV="${APP_ENV:-development}"
export SITE_URL="${SITE_URL:-http://localhost:${PORT:-8710}}"
export DATABASE_URL="${DATABASE_URL:-sqlite:///./data.db}"
PORT="${PORT:-8710}"
if lsof -iTCP:"$PORT" -sTCP:LISTEN -nP >/dev/null 2>&1; then
  echo "Порт $PORT занят. Укажите свободный PORT и соответствующий SITE_URL в .env."; exit 1
fi
[ -d .venv ] || python3 -m venv .venv
.venv/bin/python -m pip install -q -r backend/requirements.txt
(cd frontend && { [ -d node_modules ] || npm ci --silent; } && npm run build --silent)
echo "Sitewide: $SITE_URL"
exec .venv/bin/python -m uvicorn main:app --app-dir backend --no-access-log --host 127.0.0.1 --port "$PORT"
