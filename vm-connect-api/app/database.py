from __future__ import annotations

import os
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
_DATA_DIR = Path(os.getenv("SYNCLAB_DB_DIR") or str(BASE_DIR / "database")).expanduser().resolve()
_DB_FILE_ENV = os.getenv("SYNCLAB_DB_FILE")
if _DB_FILE_ENV:
    DB_PATH: Path = Path(_DB_FILE_ENV).expanduser()
    DB_DIR = DB_PATH.parent
else:
    DB_DIR = _DATA_DIR
    DB_PATH = DB_DIR / "app.db"

CREATE_ITEMS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

CREATE_USERS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    siape TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

CREATE_SESSIONS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    token TEXT NOT NULL UNIQUE,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    revoked_at TEXT,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);
"""

CREATE_MACHINES_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS machines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    machine_uuid TEXT NOT NULL UNIQUE,
    hostname TEXT NOT NULL,
    ip TEXT NOT NULL,
    mac_address TEXT NOT NULL,
    operating_system TEXT NOT NULL,
    os_version TEXT NOT NULL,
    ansible_ready INTEGER NOT NULL DEFAULT 0,
    bootstrap_completed INTEGER NOT NULL DEFAULT 0,
    last_seen TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

CREATE_SESSIONS_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_sessions_token ON sessions(token);
"""

CREATE_USERS_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_users_siape ON users(siape);
"""

CREATE_MACHINES_INDEXES_SQL = """
CREATE INDEX IF NOT EXISTS idx_machines_uuid ON machines(machine_uuid);
CREATE INDEX IF NOT EXISTS idx_machines_hostname ON machines(hostname);
CREATE INDEX IF NOT EXISTS idx_machines_ip ON machines(ip);
"""

CREATE_ONBOARDING_SESSIONS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS onboarding_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL UNIQUE,
    session_token TEXT NOT NULL UNIQUE,
    created_by_user_id INTEGER NOT NULL,
    machine_uuid TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    expires_at TEXT NOT NULL,
    completed_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (created_by_user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (machine_uuid) REFERENCES machines(machine_uuid) ON DELETE SET NULL
);
"""

CREATE_ONBOARDING_SESSIONS_INDEXES_SQL = """
CREATE INDEX IF NOT EXISTS idx_onboarding_sessions_session_id ON onboarding_sessions(session_id);
CREATE INDEX IF NOT EXISTS idx_onboarding_sessions_token ON onboarding_sessions(session_token);
CREATE INDEX IF NOT EXISTS idx_onboarding_sessions_machine ON onboarding_sessions(machine_uuid);
CREATE INDEX IF NOT EXISTS idx_onboarding_sessions_status_expires ON onboarding_sessions(status, expires_at);
"""

CREATE_SYNC_JOBS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS sync_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sync_uuid TEXT NOT NULL UNIQUE,
    machine_uuid TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'waiting',
    progress INTEGER NOT NULL DEFAULT 0,
    current_task TEXT,
    started_at TEXT,
    finished_at TEXT,
    execution_time INTEGER,
    logs TEXT,
    tool_results TEXT,
    test_run_id TEXT,
    metrics TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (machine_uuid) REFERENCES machines(machine_uuid) ON DELETE CASCADE
);
"""

CREATE_TEST_RUNS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS test_runs (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    notes TEXT,
    created_by_user_id INTEGER NOT NULL,
    machine_count INTEGER NOT NULL DEFAULT 0,
    skipped TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (created_by_user_id) REFERENCES users(id) ON DELETE CASCADE
);
"""

CREATE_SYNC_JOBS_INDEXES_SQL = """
CREATE INDEX IF NOT EXISTS idx_sync_jobs_machine ON sync_jobs(machine_uuid);
CREATE INDEX IF NOT EXISTS idx_sync_jobs_status ON sync_jobs(status);
CREATE INDEX IF NOT EXISTS idx_sync_jobs_started ON sync_jobs(started_at);
"""

CREATE_PLAYBOOK_TOOLS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS playbook_tools (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    display_name TEXT NOT NULL,
    description TEXT,
    version TEXT,
    install_method TEXT NOT NULL CHECK (install_method IN ('chocolatey','zip','msi','exe')),
    package_name TEXT,
    download_url TEXT,
    install_path TEXT,
    binary_path TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0,1)),
    create_shortcut INTEGER NOT NULL DEFAULT 1 CHECK (create_shortcut IN (0,1)),
    "order" INTEGER NOT NULL DEFAULT 0,
    fixed INTEGER NOT NULL DEFAULT 0 CHECK (fixed IN (0,1)),
    resolving INTEGER NOT NULL DEFAULT 0 CHECK (resolving IN (0,1)),
    sandbox_attempts INTEGER NOT NULL DEFAULT 0,
    last_resolved_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE (user_id, name)
);
"""

CREATE_PLAYBOOK_TOOL_ENV_VARS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS playbook_tool_env_vars (
    id TEXT PRIMARY KEY,
    tool_id TEXT NOT NULL,
    name TEXT NOT NULL,
    value TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'Machine' CHECK (scope IN ('Machine','User')),
    add_to_path INTEGER NOT NULL DEFAULT 0 CHECK (add_to_path IN (0,1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (tool_id) REFERENCES playbook_tools(id) ON DELETE CASCADE
);
"""

CREATE_PLAYBOOK_TOOLS_INDEXES_SQL = """
CREATE INDEX IF NOT EXISTS idx_playbook_tools_user_order ON playbook_tools(user_id, "order");
CREATE INDEX IF NOT EXISTS idx_playbook_tools_user_enabled ON playbook_tools(user_id, enabled);
CREATE INDEX IF NOT EXISTS idx_playbook_tools_user_name ON playbook_tools(user_id, name);
"""

CREATE_PLAYBOOK_ENV_VARS_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_env_vars_tool ON playbook_tool_env_vars(tool_id);
"""

CREATE_PLAYBOOK_TOOLS_UPDATED_AT_TRIGGER_SQL = """
CREATE TRIGGER IF NOT EXISTS trg_playbook_tools_updated_at
AFTER UPDATE ON playbook_tools
FOR EACH ROW
BEGIN
    UPDATE playbook_tools SET updated_at = datetime('now') WHERE id = OLD.id;
END;
"""


def get_connection() -> sqlite3.Connection:
    DB_DIR.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON;")
    return connection


def _columns_for(connection: sqlite3.Connection, table_name: str) -> set[str]:
    rows = connection.execute(f"PRAGMA table_info({table_name})").fetchall() or []
    return {str(r[1]) for r in rows}


def _has_any_missing(
    connection: sqlite3.Connection, table_name: str, required: set[str]
) -> bool:
    existing = _columns_for(connection, table_name)
    if not existing:
        return False  # tabela não existe ainda, CREATE TABLE IF NOT EXISTS cuidará
    return not required.issubset(existing)


def _ensure_playbook_tools_create_shortcut_column(connection: sqlite3.Connection) -> None:
    """Migração aditiva simples (ALTER TABLE ADD COLUMN).

    IMPORTANTE: `create_shortcut` NÃO entra no `required` de
    `_rebuild_playbook_tools()`. Aquele rebuild reconstrói a tabela inteira
    usando valores LITERAIS como default para quase toda coluna (não
    `COALESCE(coluna_antiga, ...)`) — ele foi desenhado para migrar de um
    schema pré-histórico sem dados reais para preservar. Rodar esse rebuild
    hoje, com ferramentas reais já cadastradas (download_url, install_path,
    package_name, enabled, etc.), APAGARIA essas configurações. Por isso
    colunas novas em cima de um schema já maduro são sempre aditivas."""
    existing = _columns_for(connection, "playbook_tools")
    if existing and "create_shortcut" not in existing:
        connection.execute(
            "ALTER TABLE playbook_tools ADD COLUMN create_shortcut INTEGER NOT NULL DEFAULT 1"
        )
        # Único ajuste retroativo seguro: o Chocolatey fixo é um gerenciador de
        # pacotes, nunca um app — um atalho pra ele é sempre errado, em 100%
        # dos bancos existentes. Ferramentas comuns ficam com o default 1
        # (usuário decide manualmente pela UI se algum caso não servir).
        connection.execute(
            "UPDATE playbook_tools SET create_shortcut = 0 WHERE name = 'chocolatey' AND fixed = 1"
        )


def _ensure_sync_jobs_tool_results_column(connection: sqlite3.Connection) -> None:
    """Migração aditiva simples: `tool_results` não tem constraint nenhuma
    (é só um JSON em texto), então `ALTER TABLE ADD COLUMN` basta — não precisa
    do rebuild completo (tabela nova + copia + rename) usado em playbook_tools,
    que só é necessário quando há UNIQUE/FK/CHECK envolvidos."""
    existing = _columns_for(connection, "sync_jobs")
    if existing and "tool_results" not in existing:
        connection.execute("ALTER TABLE sync_jobs ADD COLUMN tool_results TEXT")


def _ensure_sync_jobs_test_run_columns(connection: sqlite3.Connection) -> None:
    """Migração aditiva (mesmo raciocínio de `tool_results`): `test_run_id`
    agrupa a sincronização numa rodada de teste e `metrics` guarda o JSON de
    métricas do protocolo de testes (latência, tempos, retrato da máquina)."""
    existing = _columns_for(connection, "sync_jobs")
    if existing and "test_run_id" not in existing:
        connection.execute("ALTER TABLE sync_jobs ADD COLUMN test_run_id TEXT")
    if existing and "metrics" not in existing:
        connection.execute("ALTER TABLE sync_jobs ADD COLUMN metrics TEXT")


def _quote_col(name: str) -> str:
    """Escapa coluna com aspas duplas se for palavra reservada no SQLite.

    Necessário porque "order" é keyword SQL e causa 'syntax error near order'
    em INSERT/SELECT se não for quotado.
    """
    reserved = {"order", "group", "select", "where", "index", "table", "user"}
    if name.lower() in reserved:
        return f'"{name}"'
    return name


def _rebuild_playbook_tools(connection: sqlite3.Connection) -> None:
    """Migração idempotente playbook_tools: de schema antigo (sem user_id, sem
    fixed/resolving/sandbox_attempts/last_resolved_at) para schema novo.

    Estratégia SQLite padrão (não há ALTER TABLE ADD COLUMN com constraints
    completas para UNIQUE/FOREIGN KEY): tabela nova -> copia com defaults ->
    drop antiga -> rename -> recria índices + trigger.
    """
    required = {
        "id",
        "user_id",
        "name",
        "display_name",
        "description",
        "version",
        "install_method",
        "package_name",
        "download_url",
        "install_path",
        "binary_path",
        "enabled",
        "order",
        "fixed",
        "resolving",
        "sandbox_attempts",
        "last_resolved_at",
        "created_at",
        "updated_at",
    }
    if not _has_any_missing(connection, "playbook_tools", required):
        return

    # Limpar tabelas órfãs de execuções anteriores da migração que falharam
    # (se já existirem, o CREATE TABLE abaixo quebra no restart do entrypoint loop).
    connection.execute("DROP TABLE IF EXISTS playbook_tools_new")
    connection.execute("DROP TRIGGER IF EXISTS trg_playbook_tools_updated_at")
    for idx in (
        "idx_playbook_tools_user_order",
        "idx_playbook_tools_user_enabled",
        "idx_playbook_tools_user_name",
    ):
        connection.execute(f"DROP INDEX IF EXISTS {idx}")

    # Garantir que exista pelo menos 1 usuário para FK user_id.
    # O lifespan cria admin depois, mas migração pode rodar ANTES.
    min_user_row = connection.execute("SELECT COALESCE(MIN(id), 1) FROM users").fetchone()
    safe_uid = int((min_user_row[0] if min_user_row else None) or 1)

    connection.execute(
        """
        CREATE TABLE playbook_tools_new (
            id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL DEFAULT 1,
            name TEXT NOT NULL,
            display_name TEXT NOT NULL DEFAULT 'Ferramenta',
            description TEXT,
            version TEXT,
            install_method TEXT NOT NULL DEFAULT 'exe' CHECK (install_method IN ('chocolatey','zip','msi','exe')),
            package_name TEXT,
            download_url TEXT,
            install_path TEXT,
            binary_path TEXT NOT NULL DEFAULT 'C:\\SyncLabUnknown\\unknown.exe',
            enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0,1)),
            "order" INTEGER NOT NULL DEFAULT 0,
            fixed INTEGER NOT NULL DEFAULT 0 CHECK (fixed IN (0,1)),
            resolving INTEGER NOT NULL DEFAULT 0 CHECK (resolving IN (0,1)),
            sandbox_attempts INTEGER NOT NULL DEFAULT 0,
            last_resolved_at TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            UNIQUE (user_id, name)
        )
        """
    )

    old_cols = _columns_for(connection, "playbook_tools")
    # default_user_expr: resolve user_id quebrado ou ausente
    user_default_expr = (
        f"(CASE WHEN user_id IS NULL OR user_id NOT IN (SELECT id FROM users) "
        f"THEN {safe_uid} ELSE user_id END)"
    )
    # (coluna lógica no INSERT, nome antigo no SELECT se existir, default_expr)
    new_cols_then_defaults = [
        ("id", "id", "COALESCE(id, lower(hex(randomblob(8))))"),
        ("user_id", "user_id", user_default_expr if "user_id" in old_cols else str(safe_uid)),
        ("name", "name", "'tool_' || lower(hex(randomblob(4)))"),
        ("display_name", "display_name", "COALESCE(display_name, name, 'Ferramenta')"),
        ("description", "description", "NULL"),
        ("version", "version", "NULL"),
        ("install_method", "install_method", "'exe'"),
        ("package_name", "package_name", "NULL"),
        ("download_url", "download_url", "NULL"),
        ("install_path", "install_path", "NULL"),
        ("binary_path", "binary_path", "'C:\\SyncLabUnknown\\unknown.exe'"),
        ("enabled", "enabled", "1"),
        ("order", "order", "0"),
        ("fixed", "fixed", "0"),
        ("resolving", "resolving", "0"),
        ("sandbox_attempts", "sandbox_attempts", "0"),
        ("last_resolved_at", "last_resolved_at", "NULL"),
        ("created_at", "created_at", "CURRENT_TIMESTAMP"),
        ("updated_at", "updated_at", "CURRENT_TIMESTAMP"),
    ]

    insert_cols = ", ".join(_quote_col(c[0]) for c in new_cols_then_defaults)
    select_exprs: list[str] = []
    for new_col, old_col, default_expr in new_cols_then_defaults:
        if old_col in old_cols:
            # O SELECT usa a coluna antiga se existir.
            # O alias (AS) é necessário só para clareza e para colunas quoted.
            aliased = _quote_col(new_col)
            select_exprs.append(f"({default_expr}) AS {aliased}")
        else:
            aliased = _quote_col(new_col)
            select_exprs.append(f"({default_expr}) AS {aliased}")

    copy_sql = (
        f"INSERT INTO playbook_tools_new ({insert_cols}) "
        f"SELECT {', '.join(select_exprs)} FROM playbook_tools"
    )
    connection.execute(copy_sql)

    # Garantir unicidade (user_id, name): duplicatas recebem sufixo _dup_<id>
    # SQLite não aceita DELETE com subquery na mesma tabela em algumas versões,
    # então resolvemos por UPDATE com rowid ranking.
    dups = connection.execute(
        """
        SELECT A.id, A.user_id, A.name FROM playbook_tools_new A
        WHERE EXISTS (
            SELECT 1 FROM playbook_tools_new B
            WHERE B.user_id = A.user_id AND B.name = A.name AND B.rowid < A.rowid
        )
        """
    ).fetchall()
    for row in dups or []:
        new_name = f"{row['name']}_dup_{str(row['id'])[:6]}"
        connection.execute(
            "UPDATE playbook_tools_new SET name = ? WHERE id = ?",
            (new_name, row["id"]),
        )

    connection.execute("DROP TABLE playbook_tools")
    connection.execute("ALTER TABLE playbook_tools_new RENAME TO playbook_tools")



def _rebuild_playbook_env_vars(connection: sqlite3.Connection) -> None:
    required = {
        "id",
        "tool_id",
        "name",
        "value",
        "scope",
        "add_to_path",
        "created_at",
    }
    if not _has_any_missing(connection, "playbook_tool_env_vars", required):
        return
    # Limpar órfãs de runs anteriores da migração (matching o playbook_tools acima)
    connection.execute("DROP TABLE IF EXISTS playbook_tool_env_vars_new")
    connection.execute("DROP INDEX IF EXISTS idx_env_vars_tool")
    connection.execute(
        """
        CREATE TABLE playbook_tool_env_vars_new (
            id TEXT PRIMARY KEY,
            tool_id TEXT NOT NULL,
            name TEXT NOT NULL,
            value TEXT NOT NULL,
            scope TEXT NOT NULL DEFAULT 'Machine' CHECK (scope IN ('Machine','User')),
            add_to_path INTEGER NOT NULL DEFAULT 0 CHECK (add_to_path IN (0,1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (tool_id) REFERENCES playbook_tools(id) ON DELETE CASCADE
        )
        """
    )
    old_cols = _columns_for(connection, "playbook_tool_env_vars")
    map_cols = [
        ("id", "id", "(lower(hex(randomblob(8))))"),
        ("tool_id", "tool_id", "NULL"),
        ("name", "name", "'UNKNOWN_VAR'"),
        ("value", "value", "''"),
        ("scope", "scope", "'Machine'"),
        ("add_to_path", "add_to_path", "0"),
        ("created_at", "created_at", "CURRENT_TIMESTAMP"),
    ]
    selects = []
    for new_c, old_c, default_expr in map_cols:
        if old_c in old_cols:
            selects.append(f"COALESCE({old_c}, {default_expr}) AS {new_c}")
        else:
            selects.append(f"{default_expr} AS {new_c}")
    connection.execute(
        f"INSERT INTO playbook_tool_env_vars_new ({', '.join(c[0] for c in map_cols)}) "
        f"SELECT {', '.join(selects)} FROM playbook_tool_env_vars WHERE tool_id IN (SELECT id FROM playbook_tools)"
    )
    connection.execute("DROP TABLE playbook_tool_env_vars")
    connection.execute("ALTER TABLE playbook_tool_env_vars_new RENAME TO playbook_tool_env_vars")



def init_db() -> None:
    with get_connection() as connection:
        connection.execute(CREATE_ITEMS_TABLE_SQL)
        connection.execute(CREATE_USERS_TABLE_SQL)
        connection.execute(CREATE_SESSIONS_TABLE_SQL)
        connection.execute(CREATE_MACHINES_TABLE_SQL)
        connection.execute(CREATE_ONBOARDING_SESSIONS_TABLE_SQL)
        connection.execute(CREATE_SYNC_JOBS_TABLE_SQL)
        _ensure_sync_jobs_tool_results_column(connection)
        _ensure_sync_jobs_test_run_columns(connection)
        connection.execute(CREATE_TEST_RUNS_TABLE_SQL)

        # Migração automática: recria tabela se colunas novas faltarem
        # (o CREATE TABLE IF NOT EXISTS abaixo é no-op após o rebuild,
        #  mas é mantido para novos bancos criados do zero)
        _rebuild_playbook_tools(connection)
        _rebuild_playbook_env_vars(connection)

        connection.execute(CREATE_PLAYBOOK_TOOLS_TABLE_SQL)
        _ensure_playbook_tools_create_shortcut_column(connection)
        connection.execute(CREATE_PLAYBOOK_TOOL_ENV_VARS_TABLE_SQL)
        connection.execute(CREATE_USERS_INDEX_SQL)
        connection.execute(CREATE_SESSIONS_INDEX_SQL)
        connection.executescript(CREATE_MACHINES_INDEXES_SQL)
        connection.executescript(CREATE_ONBOARDING_SESSIONS_INDEXES_SQL)
        connection.executescript(CREATE_SYNC_JOBS_INDEXES_SQL)
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_sync_jobs_test_run ON sync_jobs(test_run_id)"
        )
        connection.executescript(CREATE_PLAYBOOK_TOOLS_INDEXES_SQL)
        connection.execute(CREATE_PLAYBOOK_ENV_VARS_INDEX_SQL)
        connection.execute(CREATE_PLAYBOOK_TOOLS_UPDATED_AT_TRIGGER_SQL)
        connection.commit()
