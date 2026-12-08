# Banco de Dados - Conexão da Máquina (ESTRUTURA REAL — sqlite3)

## Objetivo

Documentar **campo a campo, 100% fiel ao CREATE TABLE** de `app/database.py`, as entidades `machines`, `onboarding_sessions` e tabelas auxiliares de autenticação (`users` + `sessions`) que dão suporte ao fluxo de conexão Bootstrap → Heartbeat → Onboarding.

O SyncLab usa **SQLite sem ORM**. Tudo é `sqlite3.Connection` + queries parametrizadas.

---

## Localização

```
container synclab-backend  →  /srv/data/db/app.db
variáveis de ambiente (opcionais):
  SYNCLAB_DB_DIR=/srv/data/db
  SYNCLAB_DB_FILE=/srv/data/db/app.db
```

---

## Tabela `machines` (CREATE TABLE REAL)

```sql
CREATE TABLE IF NOT EXISTS machines (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    machine_uuid         TEXT NOT NULL UNIQUE,
    hostname             TEXT NOT NULL,
    ip                   TEXT NOT NULL,
    mac_address          TEXT NOT NULL,
    operating_system     TEXT NOT NULL,
    os_version           TEXT NOT NULL,
    ansible_ready        INTEGER NOT NULL DEFAULT 0,
    bootstrap_completed  INTEGER NOT NULL DEFAULT 0,
    last_seen            TEXT,
    created_at           TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at           TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

### Descrição dos Campos

| Campo | Tipo | Descrição | Obrigatório? |
|-------|------|-----------|--------------|
| `id` | INTEGER | PK autoincremental | Sim |
| `machine_uuid` | TEXT UNIQUE | UUID v4 — identificador canônico da máquina, usado em TODO o resto do sistema (inventário, playbook `--limit`, heartbeat, sync jobs). | Sim, gerado pela API no `POST /machines/register` se não vier no body. |
| `hostname` | TEXT | Nome NetBIOS / DNS da máquina. | Sim |
| `ip` | TEXT | Endereço IPv4 atual (ou IPv6). **É sobrescrito a cada heartbeat**, pois DHCP muda com frequência. | Sim |
| `mac_address` | TEXT | Endereço MAC normalizado com `:` e MAIÚSCULAS. Usado como fallback de deduplicação (upsert) se o UUID for perdido (rebuild de banco). | Sim |
| `operating_system` | TEXT | Ex: "Windows 11 Pro". | Sim |
| `os_version` | TEXT | Ex: "23H2". | Sim |
| `ansible_ready` | INTEGER (0/1) | `1` quando a máquina está pronta para rodar playbooks (OpenSSH configurado + conta Admin habilitada). É setado para 1 no primeiro Heartbeat que chega. | Sim (default 0) |
| `bootstrap_completed` | INTEGER (0/1) | `1` quando o SyncLab-Setup.ps1 chegou ao fim e criou a Tarefa Agendada de Heartbeat. Também setado no primeiro Heartbeat. | Sim (default 0) |
| `last_seen` | TEXT NULLABLE | ISO datetime UTC do último heartbeat bem sucedido. | Não (null até o primeiro hb) |
| `created_at` / `updated_at` | TEXT | Timestamps automáticos SQLite `CURRENT_TIMESTAMP`. | Sim |

### Índices de `machines`

```sql
CREATE INDEX IF NOT EXISTS idx_machines_uuid     ON machines(machine_uuid);
CREATE INDEX IF NOT EXISTS idx_machines_hostname ON machines(hostname);
CREATE INDEX IF NOT EXISTS idx_machines_ip       ON machines(ip);
```

`idx_machines_uuid` é o índice mais importante (quase todas as consultas passam por ele).

---

## Tabela `onboarding_sessions` (FALTAVA NO SPEC ANTIGO)

Entidade nova implementada em `app/bootstrap/sessions.py` + `bootstrap/router.py`. Usada para o fluxo de demonstração do TCC com QR code:

```sql
CREATE TABLE IF NOT EXISTS onboarding_sessions (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id           TEXT NOT NULL UNIQUE,
    session_token        TEXT NOT NULL UNIQUE,
    created_by_user_id   INTEGER NOT NULL,
    machine_uuid         TEXT,
    status               TEXT NOT NULL DEFAULT 'pending',
    expires_at           TEXT NOT NULL,
    completed_at         TEXT,
    created_at           TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at           TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (created_by_user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (machine_uuid) REFERENCES machines(machine_uuid) ON DELETE SET NULL
);
```

### Descrição dos campos

| Campo | Descrição |
|-------|-----------|
| `session_id` | ID curto mostrado ao admin (ex: `OB-7FG8A2`). Match em links / QR code. |
| `session_token` | Token longo, secreto enviado pelo Bootstrap para confirmar conclusão. Nunca aparece no frontend. |
| `created_by_user_id` | FK para `users` → qual admin criou a sessão. |
| `machine_uuid` | Quando a sessão é completada, aponta para a máquina registrada. `NULL` enquanto pending. |
| `status` | `pending → completed → expired → used` |
| `expires_at` | Em média 30 minutos após criação (configurável). Passou do horário, sessão vira `expired`. |
| `completed_at` | Timestamp UTC da conclusão (ou NULL). |

### Índices de `onboarding_sessions`

```sql
CREATE INDEX IF NOT EXISTS idx_onboarding_sessions_session_id    ON onboarding_sessions(session_id);
CREATE INDEX IF NOT EXISTS idx_onboarding_sessions_token         ON onboarding_sessions(session_token);
CREATE INDEX IF NOT EXISTS idx_onboarding_sessions_machine       ON onboarding_sessions(machine_uuid);
CREATE INDEX IF NOT EXISTS idx_onboarding_sessions_status_expires ON onboarding_sessions(status, expires_at);
```

---

## Tabelas de Suporte (Auth)

### Tabela `users`

```sql
CREATE TABLE IF NOT EXISTS users (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    nome           TEXT NOT NULL,
    siape          TEXT NOT NULL UNIQUE,
    password_hash  TEXT NOT NULL,
    created_at     TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at     TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```
Índice: `idx_users_siape` (UNIQUE).
- `siape` é o identificador institucional do usuário (formado só de dígitos).
- `password_hash` = bcrypt com `rounds = 12`. NUNCA texto puro.

### Tabela `sessions`

```sql
CREATE TABLE IF NOT EXISTS sessions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    token       TEXT NOT NULL UNIQUE,
    expires_at  TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    revoked_at  TEXT,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);
```
Índice: `idx_sessions_token`.
- `token` é armazenado como **SHA-256 hash do valor retornado ao cliente** (mesmo que DB seja lido, não se loga com o hash).
- `revoked_at`: setado quando o usuário faz logout.

---

## Tabela `sync_jobs` (Relacionamento)

Para manter o contexto — documentada **completamente em `spec/Funcionalidades/Sincronização/database.md`**.

```
machines (machine_uuid PK)  ─── 1:N ─── sync_jobs.machine_uuid FK (ON DELETE CASCADE)
onboarding_sessions.machine_uuid FK → machines.machine_uuid (ON DELETE SET NULL)
```

---

## Regras de Persistência (Conexão Máquina)

### Upsert no Registro (Fluxo REAL)

No `POST /machines/register` com body opcional `machine_uuid`:

```
1. Body.machine_uuid PREECHIDO?
   ├─ SIM → procura máquina `WHERE machine_uuid = ?`.
   │         Se encontrar → UPDATE de ip/hostname/mac/os/version, updated_at = now, retorna mesmo UUID.
   │         Se não → passo 2.
   │
   └─ NÃO (NULL) → passo 2.

2. Body.mac_address → procura `WHERE mac_address = ?`.
   ├─ Encontrou → UPDATE como acima, retorna UUID EXISTENTE (evita duplicata).
   └─ Não → NOVO UUID v4. INSERT completo. Retorna { machine_uuid }.
```

Isso evita duplicatas mesmo que o banco seja apagado (administrador rodou Cleanup do banco) mas a máquina Windows continua com seu `machine.json`.

### Heartbeat SEMPRE UPDATE

```sql
UPDATE machines
SET hostname = ?, ip = ?, mac_address = ?, operating_system = ?, os_version = ?,
    last_seen = ?, ansible_ready = 1, bootstrap_completed = 1, updated_at = ?
WHERE machine_uuid = ?
```
Se não houver UPDATE (linhas afetadas = 0), retorna 404 Not Found → Bootstrap tem que rodar de novo.

---

## Critérios de Aceite FINAL (Banco — Conexão Máquina)

### CA-DB-CONN-001
Toda máquina cadastrada tem `machine_uuid` único. Não existem duplicatas de UUID.

### CA-DB-CONN-002
Mesmo após 30 heartbeats com IPs diferentes, a tabela machines continua tendo **1 único registro** por machine_uuid.

### CA-DB-CONN-003
`last_seen` é atualizado em TODO heartbeat de sucesso (nunca NULL por muito tempo em máquina ligada).

### CA-DB-CONN-004
`onboarding_sessions` expira. Quando passa de `expires_at`, a sessão não pode mais ser completada.

### CA-DB-CONN-005
Deletar um usuário CASCADE deleta suas onboarding_sessions. Não há sessões órfãs.

### CA-DB-CONN-006
Deletar uma máquina CASCADE deleta os sync_jobs dela. `onboarding_sessions.machine_uuid` fica `NULL` (SET NULL).
