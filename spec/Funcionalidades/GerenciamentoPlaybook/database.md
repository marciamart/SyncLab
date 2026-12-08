# Database — Gerenciamento Dinâmico de Playbook

Schema SQLite para `app/database.py` (função `init_db()`), usando `CREATE TABLE IF NOT EXISTS` — **NÃO usar Alembic / migrations** (decisão do projeto: MVP usa `init_db()`, migrations foram descartadas).

---

## 1. Tabela `playbook_tools`

Armazena as ferramentas personalizadas do playbook de cada usuário.

```sql
CREATE TABLE IF NOT EXISTS playbook_tools (
  id                 TEXT PRIMARY KEY,                                             -- UUID. Ex: "pt_01J5XYZABC..."
  user_id            INTEGER NOT NULL,                                             -- FK → users.id. Cada usuário tem SEU playbook.
  name               TEXT    NOT NULL,                                             -- Slug normalizado: "python311", "openjdk19", "git"
  display_name       TEXT    NOT NULL,                                             -- Nome legível: "Python 3.11", "Java 19 (OpenJDK)"
  description        TEXT,                                                         -- Descrição curta (1 linha)
  version            TEXT,                                                         -- Versão ou "latest"
  install_method     TEXT    NOT NULL CHECK (install_method IN ('chocolatey','zip','msi','exe')),
  package_name       TEXT,                                                         -- Apenas se método = chocolatey (ex: "python311") ou msi de pacote
  download_url       TEXT,                                                         -- Apenas se método = zip / msi / exe (URL direta, não HTML)
  install_path       TEXT,                                                         -- Pasta alvo de instalação, ex: "C:\Java\jdk-19.0.2"
  binary_path        TEXT    NOT NULL,                                             -- Caminho COMPLETO do .exe para validação final
  enabled            INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0,1)),          -- 0/1
  "order"            INTEGER NOT NULL DEFAULT 0,                                   -- Ordem de execução (0 = primeiro). Chocolatey SEMPRE 0.
  fixed              INTEGER NOT NULL DEFAULT 0 CHECK (fixed IN (0,1)),            -- 1 = não pode editar/remover/reordenar/desativar (só Chocolatey)
  resolving          INTEGER NOT NULL DEFAULT 0 CHECK (resolving IN (0,1)),        -- 1 = Mini Agent rodando em background
  sandbox_attempts   INTEGER NOT NULL DEFAULT 0,                                   -- Quantas vezes o Agent tentou no sandbox
  last_resolved_at   TEXT,                                                         -- ISO 8601 (última vez que o Mini Agent resolveu)
  created_at         TEXT    NOT NULL DEFAULT (datetime('now')),
  updated_at         TEXT    NOT NULL DEFAULT (datetime('now')),

  -- Constraints
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  UNIQUE (user_id, name)                                                           -- Mesmo usuário não pode ter 2 ferramentas com o mesmo slug
);

CREATE INDEX IF NOT EXISTS idx_playbook_tools_user_order ON playbook_tools(user_id, "order");
CREATE INDEX IF NOT EXISTS idx_playbook_tools_user_enabled ON playbook_tools(user_id, enabled);
```

---

## 2. Tabela `playbook_tool_env_vars`

Uma ferramenta pode ter múltiplas variáveis de ambiente (ex: `JAVA_HOME`, `MAVEN_HOME`, etc). Cada variável também pode ser adicionada ao PATH.

```sql
CREATE TABLE IF NOT EXISTS playbook_tool_env_vars (
  id            TEXT PRIMARY KEY,                                                   -- UUID
  tool_id       TEXT    NOT NULL,                                                   -- FK → playbook_tools.id
  name          TEXT    NOT NULL,                                                   -- Nome da var: "JAVA_HOME", "NODE_ENV"
  value         TEXT    NOT NULL,                                                   -- Valor: "C:\Java\jdk-19.0.2"
  scope         TEXT    NOT NULL DEFAULT 'Machine' CHECK (scope IN ('Machine','User')),
  add_to_path   INTEGER NOT NULL DEFAULT 0 CHECK (add_to_path IN (0,1)),           -- 1 → value também entra no PATH (Machine ou User)
  created_at    TEXT    NOT NULL DEFAULT (datetime('now')),

  FOREIGN KEY (tool_id) REFERENCES playbook_tools(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_env_vars_tool ON playbook_tool_env_vars(tool_id);
```

---

## 3. Seed Inicial (OBRIGATÓRIO)

Na função `init_db()` (após criar as tabelas) OU no `lifespan` do FastAPI: **garantir que todo usuário existente e futuro tenha pelo menos o Chocolatey cadastrado como fixed**.

### 3.1 Regra do seed

- Se `user_id = X` **não tem NENHUMA linha em `playbook_tools`**: inserir automaticamente:
  1. **Chocolatey** (fixed=1, order=0, enabled=1) → método EXE (script PowerShell + fallback ZIP GitHub) — **essa rows NÃO PODE ser removida**.
  2. **Java 19 (OpenJDK)** (fixed=0, order=1, enabled=1) → método ZIP portable com a URL hardcoded da Microsoft + `JAVA_HOME` em env_vars. Mantém compatibilidade com o perfil padrão antigo.

### 3.2 SQL exemplo do seed (executar via Repository helper)

```sql
-- Chocolatey (fixo, ordem 0, obrigatório)
INSERT OR IGNORE INTO playbook_tools
(id, user_id, name, display_name, description, version, install_method,
 package_name, download_url, install_path, binary_path,
 enabled, "order", fixed, resolving, sandbox_attempts, last_resolved_at, created_at, updated_at)
VALUES
(
  'seed-choco-' || :user_id,
  :user_id,
  'chocolatey',
  'Chocolatey',
  'Gerenciador de pacotes para Windows (Ferramenta fixa — pré-requisito de todas as outras instalações).',
  '2.2.2',
  'exe',
  NULL,
  'https://community.chocolatey.org/install.ps1',
  'C:\ProgramData\chocolatey',
  'C:\ProgramData\chocolatey\bin\choco.exe',
  1, 0, 1, 0, 0, datetime('now'), datetime('now'), datetime('now')
);

-- Java 19 OpenJDK (editável, ordem 1, default inicial)
INSERT OR IGNORE INTO playbook_tools
(id, user_id, name, display_name, description, version, install_method,
 package_name, download_url, install_path, binary_path,
 enabled, "order", fixed, resolving, sandbox_attempts, last_resolved_at, created_at, updated_at)
VALUES
(
  'seed-java19-' || :user_id,
  :user_id,
  'openjdk19',
  'Java 19 (OpenJDK HotSpot)',
  'Kit de desenvolvimento Java 19. Instalado como fallback ZIP portable por padrão.',
  '19.0.2',
  'zip',
  NULL,
  'https://download.java.net/java/GA/jdk19.0.2/fd0341f8c85248e5a1c2efcbd2acb54f/7/GPL/openjdk-19.0.2_windows-x64_bin.zip',
  'C:\Java\jdk-19.0.2',
  'C:\Java\jdk-19.0.2\bin\java.exe',
  1, 1, 0, 0, 0, datetime('now'), datetime('now'), datetime('now')
);

-- Env var JAVA_HOME (escopo Machine, NÃO adicionar a PATH aqui — JAVA_HOME é raiz, e PATH vai pegar %JAVA_HOME%\bin no playbook)
INSERT OR IGNORE INTO playbook_tool_env_vars
(id, tool_id, name, value, scope, add_to_path, created_at)
VALUES
(
  'seed-java19-env-' || :user_id,
  'seed-java19-' || :user_id,
  'JAVA_HOME',
  'C:\Java\jdk-19.0.2',
  'Machine',
  0,
  datetime('now')
);
```

---

## 4. Repository (`app/playbook_tools/repository.py`)

Criar classe `PlaybookToolsRepository` com esses métodos. **Todas as operações sempre escopam por `user_id`**. Nunca retornar/editar uma row de outro usuário.

| Método | Assinatura | Comentário |
|---|---|---|
| `list_tools(user_id, enabled_only=False)` | `-> list[PlaybookTool]` | Todas as ferramentas do usuário, ordenadas por `order ASC`. Se `enabled_only=True`, só `enabled=1`. Sempre LEFT JOIN em `playbook_tool_env_vars` e anexar a lista na entidade. |
| `get_tool(user_id, tool_id)` | `-> Optional[PlaybookTool]` | Retorna 404 se não existe, 403 se pertence a outro usuário (verificação feita via `WHERE user_id = ? AND id = ?`). |
| `create_tool(user_id, create: PlaybookToolCreate)` | `-> PlaybookTool` | Gera UUID, calcula `order = max(order) + 1` do usuário. Insere row + todas as env_vars. Retorna com os env_vars populados. |
| `update_tool(user_id, tool_id, update: PlaybookToolUpdate)` | `-> PlaybookTool` | Update parcial: só atualiza os campos que chegaram `not None`. Se veio `env_vars: list[]` → apaga TODAS as env_vars antigas dessa tool e insere as novas. Atualiza `updated_at = now()`. **Valida**: se `fixed=1` e o payload tenta alterar `fixed`, `order`, `name`, `install_method`, `enabled=0` → **lança erro de domínio** (HTTP 400/403). |
| `delete_tool(user_id, tool_id)` | `-> bool` | Verifica `fixed=0` → DELETE com CASCADE (env_vars somem junto). Retorna True/False. Se `fixed=1` → lança `FixedToolError`. |
| `toggle_tool(user_id, tool_id, enabled: bool)` | `-> PlaybookTool` | Atalho: update só o campo `enabled`. Se `fixed=1` e `enabled=False` → bloqueia. |
| `reorder_tools(user_id, items: list[(tool_id, new_order)])` | `-> list[PlaybookTool]` | **Transação em lote**: 1) valida que todos os tool_ids pertencem ao user. 2) valida que a sequência de `new_order` é 0..N-1 SEM gaps e SEM duplicatas. 3) encontra a tool com fixed=1 e **OBRIGA que ela fique em new_order=0**; se não, aborta antes de abrir transação. 4) faz UPDATE row a row no SQLite. 5) retorna lista reordenada. |
| `mark_resolving(user_id, tool_id, flag: bool)` | `-> void` | Atualiza `resolving = flag`, `last_resolved_at = now() if flag else last_resolved_at`, `sandbox_attempts = sandbox_attempts + 1 if flag=0 else sandbox_attempts` (incrementa quando termina). |
| `upsert_default_seed_for_user(user_id)` | `-> void` | **Idempotente**: só insere seeds se `COUNT(*) == 0` para esse user. Chamado no startup, no registro de usuário novo, e em `/reset-defaults`. |
| `reset_to_defaults(user_id)` | `-> list[PlaybookTool]` | DELETE todas as rows desse user com `fixed=0`, depois roda `upsert_default_seed_for_user()`. Retorna a lista final. |
| `increment_sandbox_attempt(user_id, tool_id)` | `-> void` | Atalho: `sandbox_attempts += 1`. |

---

## 5. Regras/Constraints adicionais (defendidas no Repository / Service, não só SQL)

- [ ] **`UNIQUE (user_id, name)`**: o mesmo slug não pode repetir para o mesmo usuário. Em Python, ao criar, normalizar `name = slugify(raw_input)` (retirar acentos, lowercase, trocar espaços por hífen) antes do INSERT. Se houver conflito → 409 Conflict.
- [ ] **Chocolatey (fixed=1)** nunca pode:
  - Ser apagado.
  - Ter `enabled = 0`.
  - Ter `order != 0` após um `reorder`.
  - Ter campos chave alterados (`install_method`, `name`, etc).
- [ ] **Campos obrigatórios conforme método** (defender no Repository antes do INSERT/UPDATE):
  | `install_method` | Campos obrigatórios |
  |---|---|
  | `chocolatey` | `package_name` (não nulo) + sempre `binary_path` |
  | `zip`, `msi`, `exe` | `download_url` (não nulo) + `install_path` + sempre `binary_path` |
- [ ] **Atomicidade**: `create_tool`, `update_tool` (com troca de env_vars), `reorder_tools`, `reset_to_defaults` — todos devem rodar dentro de **1 transação SQLite** (BEGIN / COMMIT / ROLLBACK).
- [ ] **`order` não pode ter gaps**: após qualquer operação de delete ou update de ordem, o `list_tools()` deve mostrar ordem contínua. Se houver gaps, corrija no Repository (método `_ensure_contiguous_order(user_id)` chamado antes de retornar listas).
- [ ] **`updated_at`**: sempre atualizado em qualquer alteração. Use trigger SQL OU Python. Sugestão: trigger é mais seguro:
  ```sql
  CREATE TRIGGER IF NOT EXISTS trg_playbook_tools_updated_at
  AFTER UPDATE ON playbook_tools
  FOR EACH ROW
  BEGIN
    UPDATE playbook_tools SET updated_at = datetime('now') WHERE id = OLD.id;
  END;
  ```
