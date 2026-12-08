# SyncLab - imagem unica (frontend + backend) em um so container.
#
# O servidor Node do frontend escuta na porta publica ($PORT) e faz proxy de
# /api, /health e /docs para o uvicorn, que roda dentro do mesmo container em
# 127.0.0.1:8000. Usado pelo docker-compose.lab.yml / deploy-lab.ps1.

# ---------- Frontend: dependencias + build ----------
FROM node:20-bookworm-slim AS frontend-build
WORKDIR /srv/app/vm-connect-hub
ENV CI=1
COPY vm-connect-hub/package.json vm-connect-hub/package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi

ENV NODE_ENV=production
# Vazio = chamadas relativas (/api/...), atendidas pelo proxy do frontend-server.
ARG VITE_API_BASE_URL=""
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}
COPY vm-connect-hub/ ./
RUN npm run build

# ---------- Runtime: Python (API + Ansible) + Node (frontend) ----------
FROM python:3.11-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    VIRTUAL_ENV=/opt/venv \
    PATH="/opt/venv/bin:${PATH}"

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        openssh-client \
        sshpass \
        tini \
    && rm -rf /var/lib/apt/lists/*

# Somente o binario do Node (o build ja foi feito no estagio anterior).
COPY --from=frontend-build /usr/local/bin/node /usr/local/bin/node

RUN python -m venv /opt/venv \
    && /opt/venv/bin/python -m pip install --upgrade pip

WORKDIR /srv/app/vm-connect-api

COPY vm-connect-api/requirements.txt ./
RUN /opt/venv/bin/pip install -r requirements.txt \
    && /opt/venv/bin/pip install ansible-core ansible \
    && ansible-galaxy collection install --force ansible.windows community.windows

RUN echo 'export VIRTUAL_ENV="/opt/venv"' > /etc/profile.d/00-synclab.sh \
    && echo 'case ":$PATH:" in *":/opt/venv/bin:"*) ;; *) export PATH="/opt/venv/bin:$PATH";; esac' >> /etc/profile.d/00-synclab.sh \
    && chmod 644 /etc/profile.d/00-synclab.sh

COPY vm-connect-api/ ./

COPY --from=frontend-build /srv/app/vm-connect-hub/package.json /srv/app/vm-connect-hub/package.json
COPY --from=frontend-build /srv/app/vm-connect-hub/dist /srv/app/vm-connect-hub/dist
COPY --from=frontend-build /srv/app/vm-connect-hub/node_modules /srv/app/vm-connect-hub/node_modules
COPY --from=frontend-build /srv/app/vm-connect-hub/docker /srv/app/vm-connect-hub/docker

COPY start.sh /srv/app/start.sh
RUN sed -i 's/\r$//' docker-entrypoint.sh /srv/app/start.sh \
    && chmod +x docker-entrypoint.sh /srv/app/start.sh

ENV SYNCLAB_DB_DIR="/srv/data/database" \
    SYNCLAB_DB_FILE="/srv/data/database/app.db" \
    SYNCLAB_PLAYBOOKS_DIR="/srv/data/playbooks" \
    SYNCLAB_INVENTORY_FILE="/srv/data/inventory/inventory.yml" \
    SYNCLAB_LOGS_DIR="/srv/data/logs" \
    SYNCLAB_SSH_DIR="/srv/data/ssh" \
    SYNCLAB_BOOTSTRAP_SCRIPTS_DIR="/srv/app/vm-connect-api/bootstrap-scripts" \
    SYNCLAB_BOOTSTRAP_SETUP_TEMPLATE="SyncLab-Setup.ps1" \
    SYNCLAB_DEFAULT_HOMEPAGE="/dashboard" \
    UVICORN_LOG_LEVEL="info" \
    SYNC_BACKEND_HOST="127.0.0.1" \
    SYNC_BACKEND_PORT="8000" \
    NODE_ENV=production \
    PORT=10000

EXPOSE 10000

# docker-entrypoint.sh prepara /srv/data, chaves SSH e banco; depois executa start.sh.
ENTRYPOINT ["/usr/bin/tini", "--", "./docker-entrypoint.sh"]
CMD ["/srv/app/start.sh"]
