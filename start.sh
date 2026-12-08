#!/usr/bin/env bash
# Sobe backend (uvicorn, interno) e frontend (Node, porta publica) no mesmo container.
# Se qualquer um dos dois cair, o container encerra e o Docker o reinicia.
set -uo pipefail

BACKEND_PORT="${SYNC_BACKEND_PORT:-8000}"

uvicorn app.main:app \
  --host 127.0.0.1 \
  --port "${BACKEND_PORT}" \
  --log-level "${UVICORN_LOG_LEVEL:-info}" \
  --proxy-headers \
  --forwarded-allow-ips="*" &
BACKEND_PID=$!

node /srv/app/vm-connect-hub/docker/frontend-server.mjs &
FRONTEND_PID=$!

shutdown() {
  kill -TERM "${BACKEND_PID}" "${FRONTEND_PID}" 2>/dev/null || true
  wait
}
trap shutdown TERM INT

wait -n "${BACKEND_PID}" "${FRONTEND_PID}"
STATUS=$?
echo "[start] um dos processos terminou (status ${STATUS}); encerrando container."
shutdown
exit "${STATUS}"
