#!/usr/bin/env bash
# Локальный запуск без Docker: один процесс uvicorn отдаёт API и собранный фронтенд.
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -f .env ]; then
  pw="$(openssl rand -hex 8)"
  sed -e "s/^SECRET_KEY=.*/SECRET_KEY=$(openssl rand -hex 32)/" -e "s/^ADMIN_PASSWORD=.*/ADMIN_PASSWORD=$pw/" .env.example > .env
  echo "Создан .env. Вход администратора: $(grep ^ADMIN_EMAIL= .env | cut -d= -f2) / $pw"
fi
set -a; . ./.env; set +a
PORT="${PORT:-8710}"

[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r backend/requirements.txt
(cd frontend && { [ -d node_modules ] || npm install --silent; } && npm run build --silent)

if lsof -iTCP:"$PORT" -sTCP:LISTEN -nP >/dev/null 2>&1; then
  echo "Порт $PORT занят — укажите другой PORT в .env"; exit 1
fi
cd backend
export DATABASE_URL="${DATABASE_URL/sqlite:\/\/\/.\//sqlite:///../}"
echo "Sitewide: http://127.0.0.1:$PORT"
exec ../.venv/bin/uvicorn main:app --host 127.0.0.1 --port "$PORT"
