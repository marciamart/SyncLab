# Banco de Dados — Sincronização (Tabela REAL - sqlite3)

## Objetivo

Documentar, **campo a campo, 100% fiel ao código** de [app/database.py](file:///c:/Users/Márcia%20Martins/OneDrive/Desktop/UFC/TCC/projeto/vm-connect-api/app/database.py#L104-L125), a tabela `sync_jobs` e seus relacionamentos com entidades complementares (`machines`, `users`, `sessions`, `onboarding_sessions`), que o SyncLab utiliza para persistir todo o histórico e execução.

O banco é **SQLite (arquivo único em `app.db`**). Sem ORM. Sem migrações Alembic (no MVP tudo é `CREATE TABLE IF NOT EXISTS` em `init_db()`).

---

## Localização do Arquivo

No container Docker (volume `synclab-database` montado em `/srv/data/db/app.db`.

Variáveis de ambiente usadas para localização (ambas opcionais):
```bash
SYNCLAB_DB_DIR=/srv/data/db          # diretório que contém app.db
SYNCLAB_DB_FILE=/srv/data/db/app.db  # caminho COMPLETO do arquivo SQLite
```

---

## Tabela `sync_jobs` (criação real)

```sql
CREATE TABLE IF NOT EXISTS sync_jobs (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    sync_uuid        TEXT NOT NULL UNIQUE,
    machine_uuid     TEXT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'waiting',
    progress         INTEGER NOT NULL DEFAULT 0,
    current_task     TEXT,
    started_at       TEXT,
    finished_at      TEXT,
    execution_time INTEGER,
    logs             TEXT,
    created_at       TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (machine_uuid) REFERENCES machines(machine_uuid) ON DELETE CASCADE
);
```

### Descrição de CADA CAMPO (confirmado no código)

| Campo | Tipo REAL SQLite | Descrição | Preenchido em |
|-------|------------------|-----------|----------------|
| `id` | INTEGER | Chave primária autoincremental | Insert (automático SQLite) |
| `sync_uuid` | TEXT UNIQUE | UUID v4 que identifica a execução | `repository.create_sync_job()` |
| `machine_uuid` | TEXT (FK → `machines.machine_uuid`) | Identifica qual máquina da sincronização | `POST /sync/start` body |
| `status` | TEXT DEFAULT `'waiting'` | waiting / running / completed / failed | Atualizado durante execução |
| `progress` | INTEGER DEFAULT 0 | 0..100 (percentual) | SyncService checkpoints |
| `current_task` | TEXT NULLABLE | Nome da última TASK Ansible parseada do stdout (ex: `Instalar Java 19 via Chocolatey (multiplos pacotes fallback)`) | Em progress de playbook parse |
| `started_at` | TEXT NULLABLE | ISO datetime UTC (texto SQLite — a aplicação converte para `datetime.fromisoformat` na leitura) | Quando thread inicia `_execute_sync_in_background` |
| `finished_at` | TEXT NULLABLE | ISO datetime UTC (mesmo formato) | Quando Ansible encerra |
| `execution_time` | INTEGER NULLABLE | `execution_time = segundos (int(finished_at - started_at).seconds` | Pós playbook |
| `logs` | TEXT NULLABLE | Resumo estruturado (máx ~4k normalmente) contendo `sync_uuid, exit_code, play_recap_encontrado, ok/changed/unreachable/failed, tarefa_falhou=, erro_tarefa=, diagnostico=, stdout_tail= | No final (rc≠0 também salva os detalhes |
| `created_at` | TEXT DEFAULT CURRENT_TIMESTAMP | Data criação do registro (UTC SQLite) | INSERT |

### Valores possíveis de `status`

Sincronização (_SYNC_JOB_STATUSES em [schemas.py (linha 298)](file:///c:/Users/Márcia%20Martins/OneDrive/Desktop/UFC/TCC/projeto/vm-connect-api/app/schemas.py#L298-L298)):
```
waiting    → job criado mas thread ainda não pegou (≈0% - 10%)
running    → execução em andamento
completed  → 100% sucesso
failed     → 90% (parou em alguma etapa) ou exit_code ≠ 0
```

---

## Regras de Negócio Confirmadas Pelo Repository

Todas implementadas em `app/sync/repository.py`:

### 1. Singleton de máquina
Não podem existir 2 sync_jobs `status='running'` para a MESMA machine_uuid. Verificado em 2 camadas:
1. **Memória:** `_running_syncs: dict[machine_uuid → bool]` em sync/service.py
2. **Banco:** `SELECT sync_uuid FROM sync_jobs WHERE machine_uuid = ? AND status = 'running' LIMIT 1`

### 2. UPDATE de progresso é por sync_uuid único
```python
repository.update_sync_progress(sync_uuid, progress, current_task, logs_append=None, status=None)
```
Logs são **sempre concatenados (append), não substituídos. Isso garante que o histórico seja auditável.

### 3. Finalizar = completed OU failed
```python
repository.finish_sync(sync_uuid, status, execution_time, logs)
```
Sempre atualiza status, finished_at, execution_time, logs FINAL.

---

## Índices (criados CREATE_SYNC_JOBS_INDEXES_SQL`):

```sql
CREATE INDEX IF NOT EXISTS idx_sync_jobs_machine  ON sync_jobs(machine_uuid);
CREATE INDEX IF NOT EXISTS idx_sync_jobs_status   ON sync_jobs(status);
CREATE INDEX IF NOT EXISTS idx_sync_jobs_started  ON sync_jobs(started_at);
```

Índices servem para:
- Consulta `get_latest_by_machine(machine_uuid)` → consulta "último sync da máquina
- Polling frequente pelo frontend `status` → "todos sincronizações running/completadas recentes

---

## Relacionamentos REAL com a Sincronização

```
 users ──────────────────┐
(1 usuário ──► n sync_jobs (NÃO: NÃO HÁ FK AINDA)

 machines ─── 1:N ──► sync_jobs
  1 machine → N sincronizações
  machine_uuid (PK) ◄── machine_uuid (FK) [ON DELETE CASCADE]
```

⚠️ **Importante:** No banco NÃO existe relacionamento users → sync_jobs (campo `created_by_user_id`) porque o MVP ainda não salva **quem** disparou a sincronização. Essa auditoria será adicionada em versão futura. Quem inicia é sempre um usuário autenticado (Depends `get_current_user` no router), mas não tem FK.

---

## Demais Tabelas Complementares (100% do database.py)

Lista completa das tabelas do SQLite, com nome e propósito:

| Tabela | Propósito | Arquivo que manipula |
|--------|-----------|------------------|
| `items` | API exemplo inicial (CRUD demo nome/description) | main.py endpoints `/items` |
| `users` | Usuários admin (nome, siape UNIQUE, password_hash bcrypt) | `auth/repository.py` |
| `sessions` | Sessões autenticadas (user_id FK, token SHA256 UNIQUE, expires_at, revoked_at) | `auth/repository.py` |
| `machines` | Inventário de máquinas cadastradas | `machines/repository.py` |
| `onboarding_sessions` | Sessões temporárias para QR code / token bootstrap | `bootstrap/sessions.py` |
| `sync_jobs` | Histórico e progresso sincronizações (esta documentação) | `sync/repository.py` |

---

## Códigos de Sincronização Real (conforme service.py interpreta)

| exit_code do `ansible-playbook` pode ser 0/1/2/4. O SyncService mapeia assim:

| código | Significado REAL | Resultado no sync_job |
|--------|-----------------|---------------------|
| 0 | Playbook inteiro OK | status=completed, progress=100 |
| 1 ou 2 | TASK falhou (rc padrão Ansible fatal | status=failed, logs = `tarefa_falhou=, erro_tarefa=, diagnostico= |
| 4 (ANTES do bug) | Inventário hosts matched (ANTIGO, 95% trava) | **NÃO usa mais — pois tem `limit UUID |
| 4 (AGORA) / PLAY RECAP EXISTE) | TASK falhou mas inventário estava ok | status=failed diagnostico=exit_code=4_tarefa_falhou_play_recap_existe tarefa_falhou= |

---

## Critérios de Aceite FINAL de Banco (Sincronização)

### CA-DB-SYNC-001
Toda sincronização cria exatamente UM registro em `sync_jobs`, com `sync_uuid` único.

### CA-DB-SYNC-002
Uma **máquina NUNCA pode ter DOIS sync_jobs `running` simultâneos (mutex DB + memória).

### CA-DB-SYNC-003
O campo `logs` SEMPRE contém o resumo estruturado no final. Nunca fica NULL quando status é completed/failed.

### CA-DB-SYNC-004
Apagar uma `machine` CASCADE apaga também todos os sync_jobs dela (ON DELETE CASCADE).

### CA-DB-SYNC-005
`execution_time` é calculado segundos e preenchido automaticamente em caso de completed OU failed (quaisquer falhas, não só sucesso).
