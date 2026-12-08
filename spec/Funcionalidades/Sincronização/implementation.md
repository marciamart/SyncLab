# Implementação - Sincronização da Máquina (ESTRUTURA ATUAL DO CÓDIGO)

## Objetivo

Este documento **espelha a estrutura REAL** do código em `vm-connect-api/app/` conforme está no disco em 2026-08-11. Os specs antigos descreviam uma estrutura diferente (`backend/services/{sync,inventory,ansible}_service.py`, `backend/repositories/`) que NUNCA foi criada — a estrutura atual usa **módulos por domínio** (auth, bootstrap, machines, sync, inventory, ansible) onde cada módulo concentra `router.py + service.py + repository.py`.

---

## Estrutura de Pastas REAL (não há o diretório `backend/`)

```
projeto/
├─ docker-compose.yml            # orquestração: synclab-backend, synclab-frontend, synclab-database
├─ Cleanup.ps1                   # Reset SyncLab local (maquina windows alvo)
├─ spec/                         # docs (este arquivo, specs, diario)
│
├─ vm-connect-api/               # Backend (FastAPI Python 3.10, poetry + venv)
│  ├─ docker-entrypoint.sh       # ENTRYPOINT do container backend
│  ├─ pyproject.toml             # Dependências Poetry
│  ├─ Dockerfile
│  ├─ bootstrap-scripts/
│  │   └─ SyncLab-Setup.ps1      # Bootstrap Windows (habilita Admin, OpenSSH, PowerShell DefaultShell,
│  │                             #   chave pub SSH, registro API, ScheduledTask Heartbeat)
│  ├─ tests/
│  │   ├─ test_sync.py
│  │   ├─ test_heartbeat.py
│  │   ├─ test_inventory.py
│  │   ├─ test_machines.py
│  │   ├─ test_bootstrap_pk.py
│  │   ├─ test_onboarding_sessions.py
│  │   ├─ test_auth_flow.py
│  │   ├─ test_security.py
│  │   └─ test_repositories.py
│  │
│  └─ app/
│     ├─ main.py                 # FastAPI app, inclui routers: auth + machines + bootstrap + sync
│     ├─ database.py             # SQLite init: 7 tabelas (items, users, sessions, machines,
│     │                          #   onboarding_sessions, sync_jobs) + conexão row_factory
│     ├─ schemas.py              # Pydantic models GLOBAL (todos os Request/Response)
│     │
│     ├─ ansible/
│     │  ├─ runner.py            # AnsiblePaths + ensure_playbook_dirs + write_inventory compat,
│     │  │                       #   _write_default_playbook(), run_playbook_for_machine()
│     │  └─ playbooks/
│     │      ├─ default_profile.yml   # gerado a partir do runner.py
│     │      └─ ping_all.yml
│     │
│     ├─ inventory/
│     │  └─ generator.py         # write_inventory(): lê machines do SQLite, gera inventory.yml
│     │                          #   (hosts são identificados por machine_uuid)
│     ├─ machines/
│     │  ├─ router.py            # /machines/* endpoints
│     │  ├─ service.py           # regras de negócio do cadastro/heartbeat/status
│     │  └─ repository.py        # CRUD da tabela machines
│     │
│     ├─ sync/                   # ⚙️ SINCronização - módulo principal
│     │  ├─ router.py            # /api/v1/sync/start, /api/v1/sync/{sync_id}, /api/v1/sync/inventory/update
│     │  ├─ service.py           # SyncService: start_sync(), _execute_sync_in_background(),
│     │  │                       #   _summary_from_result(rc, out, err, dur)
│     │  └─ repository.py        # CRUD tabela sync_jobs + consulta latest por máquina
│     │
│     ├─ auth/
│     │  ├─ router.py            # /auth/register, /auth/login, /auth/logout, /auth/me
│     │  ├─ service.py           # registra usuário (bcrypt), autentica, sessão
│     │  ├─ repository.py        # users, sessions
│     │  └─ security.py          # bcrypt, get_current_user, parse_datetime
│     │
│     ├─ bootstrap/
│     │  ├─ router.py            # /bootstrap/public-key, /onboarding-sessions (create, complete,
│     │  │                       #   status, attach-machine, list-by-user)
│     │  ├─ keys.py              # ensure_keys(): gera/recupera Ed25519 synclab_ed25519
│     │  └─ sessions.py          # OnboardingSessionService
│     │
│     └─ ssh/
│        ├─ synclab_ed25519         (gerada em runtime)
│        └─ synclab_ed25519.pub     (copiada na máquina alvo)
│
└─ vm-connect-frontend/          # (ainda não criado no disco em 2026-08-11)
```

---

## Responsabilidades (Implementadas = Módulos)

### 🔐 auth/
- `security.py`: geração/validação de tokens de sessão (`bearer_token = sha256(token)`) armazenados em tabela `sessions`, hash de senha bcrypt.
- `router.py` → endpoints (todos sob prefixo **`/api/v1/auth`**):
  - `POST /api/v1/auth/register` → cria usuário
  - `POST /api/v1/auth/login` → cria sessão (expira em 24h padrão)
  - `POST /api/v1/auth/logout` → revoga sessão
  - `GET  /api/v1/auth/me` → retorna `UserResponse`

### 👢 bootstrap/
- `keys.py`: gera chave Ed25519 se não existir em `ssh/synclab_ed25519`, valida permissões 600.
- `sessions.py`: serviço de onboarding (usado quando o admin quer gerar um QR code para o técnico rodar o Bootstrap na máquina alvo sem ter acesso a login).
- `router.py` → prefixo **`/api/v1/bootstrap`**:
  - `GET  /api/v1/bootstrap/public-key?format=text|json` → retorna chave pública do servidor.
  - `POST /api/v1/bootstrap/onboarding-sessions` → cria sessão pending (expira em N minutos).
  - `GET  /api/v1/bootstrap/onboarding-sessions/{session_id}` → verifica se completou.
  - `POST /api/v1/bootstrap/onboarding-sessions/{session_id}/complete` → marca como completed.
  - `POST /api/v1/bootstrap/onboarding-sessions/{session_id}/attach-machine` → linka `session → machine_uuid`.
  - `GET  /api/v1/bootstrap/scripts/synclab-{setup,bootstrap,heartbeat}.ps1` → download scripts com interpolação URL base.
  - `GET  /api/v1/bootstrap/inventory` / `POST /api/v1/bootstrap/inventory/refresh` → inventário.

### 💻 machines/
- `repository.py`: queries puras do SQLite (INSERT machines, UPDATE by UUID, find UUID/MAC/hostname).
- `service.py`: regras de UPSERT na hora de registro (match por UUID OU por MAC se cliente já tem machine.json).
- `router.py` → prefixo **`/api/v1/machines`**:
  - `POST /api/v1/machines/register`  { hostname, ip, mac, os, version, [machine_uuid?] }
  - `POST /api/v1/machines/heartbeat` { machine_uuid, hostname, ip, mac, os, version }
  - `GET  /api/v1/machines/{uuid}` → `MachineResponse` (Bearer)
  - `GET  /api/v1/machines/{uuid}/status` → `{ registered, ansible_ready, last_seen }` (sem auth)
  - `GET  /api/v1/machines` → lista todas (Bearer)

### 🗂️ inventory/
- `generator.py`: `write_inventory()` → retorna `(path, host_count, generated_at)`. Funções `inventory_info()` para só consultar sem regravar.

### ⚙️ sync/ — MÓDULO SINCronização
```
sync/router.py ──► sync/service.py ──► sync/repository.py (SQLite sync_jobs)
                           │
                           ├──────► inventory/generator.py (refresh inventário)
                           ├──────► machines/service.py (valida máquina + ansible_ready)
                           └──────► ansible/runner.py   (executa o playbook real)
```
- **NÃO existe `AnsibleService` separado.** Tudo de Ansible está em `ansible/runner.py` com funções puras.
- **Endpoints sob `/api/v1/sync`** (todos com Bearer):
  - `POST /api/v1/sync/start` → cria job, dispara thread, retorna 201
  - `GET  /api/v1/sync/{sync_id}` → status polling (NÃO tem /status/ no path!)
  - `POST /api/v1/sync/inventory/update` → refresh inventário manual
- **Progresso em background thread**: `start_sync(machine_uuid)` retorna imediatamente `{ sync_id, status: running }` e dispara `_execute_sync_in_background()` via `threading.Thread`.
- **Mutex por máquina**: `_running_syncs: dict[machine_uuid, bool]` em memória do backend.

### 🤖 ansible/
- `runner.py`:
  - Classe `AnsiblePaths` (typed) com todos os paths resolvidos (importado de `inventory.generator`).
  - `ensure_playbook_dirs()` → cria diretórios do volume Docker (se não existir).
  - `_write_default_playbook()` → gera `default_profile.yml` PERMANENTE (só Chocolatey + Java 19 + JAVA_HOME + PATHs + validação).
  - Classe `AnsibleRunner.run_playbook(playbook_name, *, limit, extra_vars, tags, verbosity, timeout)` → subprocess real.
  - Função wrapper top-level `run_playbook(...)` → `AnsibleRunner().run_playbook(...)`.

---

## Fluxo de Execução da Sincronização (CÓDIGO vs ESPEC)

| Etapa | Implementação em |
|-------|-----------------|
| 1. Botão "Sincronizar Máquina" | `vm-connect-frontend` (ainda não criado) chama **`POST /api/v1/sync/start`** |
| 2. Validação de autenticação | FastAPI Depends(`require_authenticated_user`) em `sync/router.py` |
| 3. Validação da máquina (bootstrap, heartbeat, ansible_ready, sem running) | `machines/service.py` + `sync/repository.py` (check running) + `_running_syncs` |
| 4. Registro sync_job inicial (0% - waiting) | `sync/repository.py` → INSERT sync_jobs |
| 5. Refresh inventário **ANTES DO PLAYBOOK** | `inventory/generator.write_inventory()` |
| 6. Pré-validação inventário por host UUID | `ansible-inventory --host <uuid>` em `ansible/runner.run_playbook()` |
| 7. Executar playbook (35% - ansible) | `ansible/runner.AnsibleRunner().run_playbook(limit=uuid)` |
| 8. Capturar progresso (50, 65, 85, 90) | `sync/service.py` atualiza checkpoints via `update_sync_progress` |
| 9. Resumo + Diagnóstico Inteligente | `sync/service._summary_from_result()` (exit_code 0 vs 1-2 vs 4 c/ PLAY RECAP) |
| 10. Finaliza sync_job (100% ou failed) | `sync/repository.py` UPDATE |
| 11. Frontend polling | Loop **`GET /api/v1/sync/{sync_id}`** a cada ~2 segundos |

---

## Módulos NÃO EXISTEM (como estava no spec antigo — foi substituído)

| No spec antigo: | REALIDADE: |
|-----------------|-----------|
| `backend/services/sync_service.py` | `app/sync/service.py` |
| `backend/services/inventory_service.py` | `app/inventory/generator.py` (função `write_inventory()`) |
| `backend/services/ansible_service.py` | `app/ansible/runner.py` (runner) |
| `backend/repositories/machine_repository.py` | `app/machines/repository.py` |
| `backend/repositories/sync_repository.py` | `app/sync/repository.py` |
| `backend/models/machine.py` | Tudo SQLite cru — `app/database.py` + `app/machines/repository.py` (não usa ORM) |
| `backend/models/sync_job.py` | idem — SQLite cru em `app/sync/repository.py` |
| `backend/schemas/sync.py` | `app/schemas.py` **centralizado** com todos os models pydantic |

---

## Persistência (SQLite cru, NÃO HÁ ORM)

Nenhum SQLAlchemy/Tortoise/Peewee. Tudo é `sqlite3.Connection` + `connection.execute(SQL, params)` em `database.py` (função `get_connection()` retorna conexão com `row_factory = sqlite3.Row` e `PRAGMA foreign_keys = ON;`).

Isso simplifica o TCC e garante performance 0 overhead.

---

## Critérios de Aceite FINAIS de Implementação

### CA-IMP-001
A arquitetura segue os módulos `auth`, `bootstrap`, `machines`, `inventory`, `ansible`, `sync` — cada um com no máximo 4 arquivos (`__init__.py`, `router.py`, `service.py`, `repository.py`) — NÃO há `services/` central nem `repositories/` central.

### CA-IMP-002
Toda sincronização passa obrigatoriamente por:
1. **Atualiza inventário** antes
2. **Pré-valida** o host no inventário
3. **Executa playbook em background thread** (API retorna sync_id imediatamente, sem blocking)
4. **Salva diagnóstico** `_summary_from_result` no sync_job.logs

### CA-IMP-003
Não há hardcoding de paths Windows no runner.py — tudo usa **raw strings Python** (`r"C:\..."`) e concatenação `"\n".join([...])` para evitar BACKSPACE `\x08` no YAML gerado.

### CA-IMP-004
Múltiplas sincronizações simultâneas da MESMA máquina são rejeitadas em 2 níveis:
- Memória (`_running_syncs`)
- Banco (`SELECT sync_jobs WHERE machine_uuid = ? AND status = running LIMIT 1`)
