# API de Sincronização — ENDPOINTS REAIS (100% confirmados no código)

## Objetivo

Documentar **cada endpoint real** dos módulos `sync/`, `machines/`, `inventory/`, `auth/` e `bootstrap/` do SyncLab (FastAPI). Este documento é a **verdade final** conforme a implementação em:

- `vm-connect-api/app/sync/router.py` (prefix `/api/v1/sync`)
- `vm-connect-api/app/machines/router.py` (prefix `/api/v1/machines`)
- `vm-connect-api/app/auth/router.py` (prefix `/api/v1/auth`)
- `vm-connect-api/app/bootstrap/router.py` (prefix `/api/v1/bootstrap`)
- `vm-connect-api/app/main.py` (endpoints demo `/health`, `/items`)

> ⚠️ **REGRA GERAL DE PREFIXO:** Todo router usa `APIRouter(prefix="/api/v1/...")`. NÃO existem endpoints sem `/api/v1` fora os demo de `main.py`.

---

## Prefixos (Confirmados 100% no código)

| Router | Prefix HTTP REAL | Tags OpenAPI |
|--------|------------------|--------------|
| auth.router | **`/api/v1/auth`** | auth |
| machines.router | **`/api/v1/machines`** | machines |
| bootstrap.router | **`/api/v1/bootstrap`** | bootstrap, onboarding-sessions, inventory, bootstrap-download |
| sync.router | **`/api/v1/sync`** | sync |
| items demo | `/items` (direto em main.py) | — |
| health demo | `/health` (direto em main.py) | — |

CORS permite origens padrão: `http://localhost:5173`, `:4173`, `:3000` e regex localhost IPv4/IPv6. Variáveis de ambiente: `CORS_ALLOW_ORIGINS`, `CORS_ALLOW_ORIGIN_PATTERN`.

---

## 1. Módulo Sincronização (`app/sync/router.py`)

Prefix: **`/api/v1/sync`** (todos os endpoints autenticados).

### 1.1 Iniciar Sincronização
```
POST /api/v1/sync/start
Auth: Bearer token obrigatório (Depends require_authenticated_user)
```
Body `SyncStartRequest`:
```json
{ "machine_uuid": "550e8400-e29b-41d4-a716-446655440000" }
```
**Validações (pré-checks na ordem):**
1. Usuário autenticado (Bearer token válido)
2. Máquina existe no banco (`find_by_uuid`)
3. `ansible_ready = true`
4. `bootstrap_completed = true`
5. **Não há** sync_job com status=running para esta máquina (nível banco)
6. **Não há** `_running_syncs[machine_uuid]` em memória
7. Inventário **regenerado** + pré-check `ansible-inventory --host machine_uuid`

Response **`201 Created`** (não 202!):
```json
{ "sync_id": "sync_uuid_abc", "status": "running" }
```
Thread em background dispara `_execute_sync_in_background()` — a API retorna IMEDIATAMENTE.

---

### 1.2 Consultar Status da Sincronização
```
GET /api/v1/sync/{sync_id}
Auth: Bearer token
```
> ⚠️ **NÃO há `/status/` no path.** O spec antigo dizia `/sync/status/{sync_uuid}` — ERRADO. O path é só `/{sync_id}`.

Response `SyncStatusResponse`:
```json
{
  "sync_id": "sync_uuid_abc",
  "machine_uuid": "...",
  "status": "running | completed | failed | waiting",
  "progress": 65,
  "current_step": "Instalar Java 19 via Chocolatey (multiplos pacotes fallback)",
  "started_at": "2026-08-11T15:22:01",
  "finished_at": null,
  "execution_time": null,
  "logs": "progress_checkpoint=65 ...",
  "created_at": "2026-08-11T15:22:00"
}
```
Usado pelo polling do frontend (a cada ~2s).

---

### 1.3 Atualizar Inventário Manualmente (endpoint EXISTE — spec antigo disse que não!)
```
POST /api/v1/sync/inventory/update
Auth: Bearer token
```
> ⚠️ **ANTIGO spec errado:** Disse que `POST /api/v1/inventory/update` **não existe** — MENTIRA! Ele EXISTE AQUI, dentro do sync router. Responde `InventoryFile`.

Response:
```json
{
  "path": "/srv/data/inventory/inventory.yml",
  "host_count": 3,
  "generated_at": "2026-08-11T15:22:00"
}
```
É um atalho para forçar regeneração do inventário sem rodar sync. O inventário **também** é regenerado automaticamente:
1. **Startup do backend** (`lifespan` em main.py → `write_inventory()`)
2. **Antes de TODO playbook** (sync/service `_execute_sync_in_background()`)

---

## 2. Módulo Máquinas (`app/machines/router.py`)

Prefix: **`/api/v1/machines`**.

### 2.1 Registrar Máquina (Bootstrap ou manual)
```
POST /api/v1/machines/register
Auth: NÃO EXIGE autenticação (Bootstrap roda sem credencial inicial)
```
Body `MachineRegisterRequest`:
```json
{
  "hostname": "LAB-PC-01",
  "ip": "192.168.0.15",
  "mac": "AA:BB:CC:DD:EE:FF",
  "os": "Windows 11 Pro",
  "version": "23H2",
  "machine_uuid": null
}
```
⚠️ **Upsert inteligente** (`machine_uuid` opcional):
- Se `machine_uuid` for enviado → match por UUID → UPDATE
- Senão → match por MAC → se existir retorna UUID existente; senão cria novo.

Response **`201 Created`**:
```json
{ "machine_uuid": "550e8400-e29b-41d4-a716-446655440000" }
```

---

### 2.2 Heartbeat da Máquina (Scheduled Task Windows)
```
POST /api/v1/machines/heartbeat
Auth: NÃO EXIGE (executado pela Task Scheduler SYSTEM)
```
Body `MachineHeartbeatRequest`:
```json
{
  "machine_uuid": "550e8400-e29b-41d4-a716-446655440000",
  "hostname": "LAB-PC-01",
  "ip": "192.168.0.36",
  "mac": "AA:BB:CC:DD:EE:FF",
  "os": "Windows 11 Pro",
  "version": "23H2",
  "timestamp": null
}
```
Response:
```json
{ "status": "online" }
```
Efeitos colaterais: `ansible_ready = true`, `bootstrap_completed = true`, `last_seen = utcnow`.

---

### 2.3 Consultar Status da Máquina (RESUMIDO, sem auth)
```
GET /api/v1/machines/{machine_uuid}/status
Auth: NÃO EXIGE (usado no onboarding pelo frontend para polling)
```
Retorna resumo simples `MachineStatusResponse`:
```json
{
  "registered": true,
  "ansible_ready": true,
  "last_seen": "2026-08-11T15:22:00"
}
```

---

### 2.4 Consultar Máquina (COMPLETA, com auth)
```
GET /api/v1/machines/{machine_uuid}
Auth: Bearer obrigatório
```
Retorna `MachineResponse` completo:
```json
{
  "id": 1,
  "machine_uuid": "550e8400...",
  "hostname": "LAB-PC-01",
  "ip": "192.168.0.36",
  "mac_address": "AA:BB:CC:DD:EE:FF",
  "operating_system": "Windows 11 Pro",
  "os_version": "23H2",
  "ansible_ready": true,
  "bootstrap_completed": true,
  "last_seen": "2026-08-11T15:22:00",
  "created_at": "...",
  "updated_at": "..."
}
```

---

### 2.5 Listar Todas as Máquinas
```
GET /api/v1/machines
Auth: Bearer obrigatório
```
Response: lista de `MachineResponse` (sem paginação no MVP atual — apenas `service.list_machines()`).

---

## 3. Módulo Auth (`app/auth/router.py`)

Prefix: **`/api/v1/auth`**.

### 3.1 Registrar usuário
```
POST /api/v1/auth/register         # Auth: NÃO
```
Body:
```json
{ "nome": "Marcia Silva", "siape": "1234567", "senha": "....", "confirmar_senha": "...." }
```
- `siape` UNIQUE no banco (índice `idx_users_siape`).
- `senha` guardada como `bcrypt.hashpw(...)`.

Response **`201 Created`**: `UserResponse { id, nome, siape, created_at }`.

### 3.2 Login
```
POST /api/v1/auth/login            # Auth: NÃO
```
Body `{ siape, senha }`.
Response:
```json
{ "access_token": "sha256...", "token_type": "Bearer", "expires_at": "ISO UTC" }
```
Sessão expira em 24h default. Token armazenado em `sessions` como hash SHA-256.

### 3.3 Eu mesmo
```
GET /api/v1/auth/me                # Auth: Bearer
```
Retorna `UserResponse`. Também aceita cookie `sync_session` como fallback.

### 3.4 Logout
```
POST /api/v1/auth/logout           # Auth: Bearer (ou cookie sync_session)
```
Marca `sessions.revoked_at = now()`.
Response: `{ "message": "Sessao encerrada com sucesso." }`

---

## 4. Módulo Bootstrap (`app/bootstrap/router.py`) — CHAVE + ONBOARDING + SCRIPTS

Prefix: **`/api/v1/bootstrap`**. Possui 4 grupos: chave pública, onboarding sessions, scripts para download, inventário.

---

### 4.1 Grupo: Chave Pública

#### Obter Chave Pública do Servidor
```
GET /api/v1/bootstrap/public-key
Query ?format=text|json   (opcional — default = json)
Auth: NÃO
```
Se `?format=text` → retorna chave como texto puro `text/plain`.
Se default → `PublicKeyResponse`:
```json
{
  "public_key": "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAA...",
  "comment": "synclab-server",
  "generated_at": "ISO UTC"
}
```
Usado por `SyncLab-Setup.ps1` para gravar em `C:\ProgramData\ssh\administrators_authorized_keys`.

---

### 4.2 Grupo: Onboarding Sessions (fluxo QR Code / demonstração)

> ⚠️ **ANTIGO spec errado:** Dizia prefix `/onboarding-sessions`. NA VERDADE tudo está dentro de `/api/v1/bootstrap/onboarding-sessions/`.

| Endpoint REAL | Descrição | Auth? |
|---------------|-----------|-------|
| `POST /api/v1/bootstrap/onboarding-sessions?ttl_minutes=30` | Cria sessão `pending` + `expires_at`. | Bearer (admin cria) |
| `GET /api/v1/bootstrap/onboarding-sessions/{session_id}` | Consulta status da sessão. | Bearer (admin) |
| `POST /api/v1/bootstrap/onboarding-sessions/{session_id}/complete` | Bootstrap avisa que concluiu. Body = `{session_token, machine_uuid}`. | NÃO (cliente Windows só tem o token) |
| `POST /api/v1/bootstrap/onboarding-sessions/{session_id}/attach-machine` | Linka sessão com máquina já registrada. Body = `{machine_uuid}`. | Bearer |
| `GET /api/v1/bootstrap/onboarding-sessions/mine` | **NÃO EXISTE no código!** (spec antigo inventou) | — |

Status possíveis onboarding session (`_ONBOARDING_SESSION_STATUSES` em schemas.py):
```
pending → used → completed / expired
```

---

### 4.3 Grupo: Scripts para Download (NOVOS endpoints — NÃO estavam em spec antigo!)

Todos exigem **Bearer auth** (só admin baixa os scripts):

| Endpoint | Arquivo servido | Interpolação? |
|----------|-----------------|---------------|
| `GET /api/v1/bootstrap/scripts/synclab-setup.ps1?api_base_url=...&session_id=...` | `SyncLab-Setup.ps1` | **SIM!** Substitui `${{SYNCLAB_API_BASE_URL}}`, `${{SYNCLAB_ONBOARDING_SESSION_ID}}`, `${{SYNCLAB_ONBOARDING_SESSION_TOKEN}}` (se `session_id` fornecido, busca o token do banco e injeta). |
| `GET /api/v1/bootstrap/scripts/synclab-bootstrap.ps1?api_base_url=...` | `SyncLab-Bootstrap.ps1` | Sim — só api_base_url |
| `GET /api/v1/bootstrap/scripts/synclab-heartbeat.ps1?api_base_url=...` | `SyncLab-Heartbeat.ps1` | Sim — só api_base_url |

Todos retornam `Content-Disposition: attachment; filename="<script>.ps1"` e `Content-Type: application/octet-stream`.

---

### 4.4 Grupo: Inventário (Endpoint EXTRA no bootstrap — NÃO estava documentado!)

| Endpoint | Descrição | Auth? |
|----------|-----------|-------|
| `GET /api/v1/bootstrap/inventory` | Retorna `InventoryFile` (path, host_count, generated_at) — **apenas consulta, não altera**. | Bearer |
| `POST /api/v1/bootstrap/inventory/refresh` | **Força `write_inventory()` imediatamente** e retorna `InventoryFile`. Equivalente ao `POST /api/v1/sync/inventory/update` mas no bootstrap router. | Bearer |

> 💡 Existem **DOIS endpoints** para refresh de inventário no MVP: um em `/sync`, um em `/bootstrap`. Fazem a mesma coisa. UI pode usar qualquer um.

---

## 5. Endpoints Demo (main.py, não core TCC)

```
GET  /health                    # { "status":"ok", "database":"sqlite" }
GET  /items                     # lista demo
GET  /items/{item_id}           # item único
POST /items                     # criar item demo
```
Foram usados só no boilerplate inicial. Não são usados pela UI do SyncLab.

---

## 6. Códigos HTTP de Erro (todos confirmados nos routers)

| Status HTTP | Cenário REAL de uso |
|--------|---------|
| `200 OK` | Consultas, heartbeats, logout, inventory update |
| `201 Created` | Registro de máquina, início de sincronização, registro de usuário, criação onboarding-session |
| `400 Bad Request` | (raro) usado por responses default; na prática pydantic usa 422 |
| `401 Unauthorized` | Token Bearer ausente / expirado / revogado / hash não encontrado |
| `404 Not Found` | Máquina não existe, sync_job não existe, onboarding_session não existe, script não encontrado |
| `409 Conflict` | SIAPE já cadastrado, sync já running na mesma máquina, onboarding session já concluída |
| `410 Gone` | Onboarding session expirada (exclusivo) |
| `422 Unprocessable Entity` | Validação Pydantic (UUID inválido, IP/MAC, SIAPE com letras, senha <8 chars...) |
| `500 Internal` | Erro inesperado / Ansible crash / SQLite lock |
