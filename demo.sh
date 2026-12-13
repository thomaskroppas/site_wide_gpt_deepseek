#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
if [[ "${1:-}" == "--stop" ]]; then
  if [[ -d .run/demo && ! -L .run/demo && -f .run/demo/demo.marker ]]; then
    touch .run/demo/stop-request
    echo "Демосервер остановится в течение нескольких секунд."
  else
    echo "Деморежим ещё не запускался."
  fi
  exit 0
fi
(cd frontend && npm run build --silent)
exec env -i PATH="$PATH" LANG="${LANG:-en_US.UTF-8}" HOME="$HOME" .venv/bin/python backend/demo.py "$@"
