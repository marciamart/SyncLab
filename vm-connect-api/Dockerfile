FROM python:3.11-slim AS base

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

RUN python -m venv /opt/venv \
    && /opt/venv/bin/python -m pip install --upgrade pip

WORKDIR /srv/app/vm-connect-api

COPY requirements.txt ./
RUN /opt/venv/bin/pip install -r requirements.txt \
    && /opt/venv/bin/pip install ansible-core ansible \
    && ansible-galaxy collection install --force ansible.windows community.windows

RUN echo 'export VIRTUAL_ENV="/opt/venv"' > /etc/profile.d/00-synclab.sh \
    && echo 'case ":$PATH:" in *":/opt/venv/bin:"*) ;; *) export PATH="/opt/venv/bin:$PATH";; esac' >> /etc/profile.d/00-synclab.sh \
    && chmod 644 /etc/profile.d/00-synclab.sh

COPY . .

RUN chmod +x docker-entrypoint.sh

EXPOSE 8000

ENV SYNCLAB_DB_DIR="/srv/data/database" \
    SYNCLAB_DB_FILE="/srv/data/database/app.db" \
    SYNCLAB_PLAYBOOKS_DIR="/srv/data/playbooks" \
    SYNCLAB_INVENTORY_FILE="/srv/data/inventory/inventory.yml" \
    SYNCLAB_LOGS_DIR="/srv/data/logs" \
    SYNCLAB_SSH_DIR="/srv/data/ssh" \
    SYNCLAB_BOOTSTRAP_SCRIPTS_DIR="/srv/app/vm-connect-api/bootstrap-scripts" \
    SYNCLAB_BOOTSTRAP_SETUP_TEMPLATE="SyncLab-Setup.ps1" \
    SYNCLAB_DEFAULT_HOMEPAGE="/dashboard" \
    UVICORN_HOST="0.0.0.0" \
    UVICORN_PORT="8000" \
    UVICORN_LOG_LEVEL="info"

ENTRYPOINT ["/usr/bin/tini", "--", "./docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
