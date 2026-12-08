#!/usr/bin/env bash
set -euo pipefail

export VIRTUAL_ENV="${VIRTUAL_ENV:-/opt/venv}"
if [[ ":$PATH:" != *":/opt/venv/bin:"* ]]; then
  export PATH="/opt/venv/bin:${PATH}"
fi

DATA_DIR="/srv/data"
DB_DIR="${SYNCLAB_DB_DIR:-${DATA_DIR}/database}"
PLAYBOOKS_DIR="${SYNCLAB_PLAYBOOKS_DIR:-${DATA_DIR}/playbooks}"
if [ -n "${SYNCLAB_INVENTORY_FILE:-}" ]; then
  INVENTORY_FILE="${SYNCLAB_INVENTORY_FILE}"
else
  INVENTORY_FILE="${DATA_DIR}/inventory/inventory.yml"
fi
INVENTORY_DIR="$(dirname "${INVENTORY_FILE}")"
LOGS_DIR="${SYNCLAB_LOGS_DIR:-${DATA_DIR}/logs}"
SSH_DIR="${SYNCLAB_SSH_DIR:-${DATA_DIR}/ssh}"

export SYNCLAB_DB_DIR="${DB_DIR}"
export SYNCLAB_DB_FILE="${SYNCLAB_DB_FILE:-${DB_DIR}/app.db}"
export SYNCLAB_PLAYBOOKS_DIR="${PLAYBOOKS_DIR}"
export SYNCLAB_INVENTORY_FILE="${INVENTORY_FILE}"
export SYNCLAB_LOGS_DIR="${LOGS_DIR}"
export SYNCLAB_SSH_DIR="${SSH_DIR}"

mkdir -p "${DB_DIR}" "${PLAYBOOKS_DIR}" "${INVENTORY_DIR}" "${LOGS_DIR}" "${SSH_DIR}"
chmod 700 "${SSH_DIR}" 2>/dev/null || true

DEFAULT_SSH_KEY="${SSH_DIR}/synclab_id_ed25519"
if [ ! -f "${DEFAULT_SSH_KEY}" ]; then
  ssh-keygen -t ed25519 -a 100 -C "synclab@container" -N "" -f "${DEFAULT_SSH_KEY}" >/dev/null 2>&1 || {
    ssh-keygen -t rsa -b 4096 -C "synclab@container" -N "" -f "${DEFAULT_SSH_KEY}" >/dev/null 2>&1 || true
  }
  [ -f "${DEFAULT_SSH_KEY}" ] && chmod 600 "${DEFAULT_SSH_KEY}" 2>/dev/null || true
  [ -f "${DEFAULT_SSH_KEY}.pub" ] && chmod 644 "${DEFAULT_SSH_KEY}.pub" 2>/dev/null || true
fi

if [ -f "${DEFAULT_SSH_KEY}.pub" ] && [ ! -f "${SSH_DIR}/synclab_ed25519.pub" ]; then
  cp -f "${DEFAULT_SSH_KEY}.pub" "${SSH_DIR}/synclab_ed25519.pub" 2>/dev/null || true
  cp -f "${DEFAULT_SSH_KEY}" "${SSH_DIR}/synclab_ed25519" 2>/dev/null || true
fi

KNOWN_HOSTS="${SSH_DIR}/known_hosts"
touch "${KNOWN_HOSTS}"
chmod 644 "${KNOWN_HOSTS}" 2>/dev/null || true

if [ -f init_db.py ]; then
  echo "[entrypoint] Inicializando banco SQLite..."
  python init_db.py
fi

if [ "${1:-}" = "bash" ] || [ "${1:-}" = "sh" ] || [ "${1:-}" = "shell" ]; then
  exec bash
fi

echo "[entrypoint] Iniciando API SyncLab..."
exec "$@"
