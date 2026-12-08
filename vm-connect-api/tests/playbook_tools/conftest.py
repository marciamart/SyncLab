from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Iterator
from uuid import uuid4

import pytest

from app.database import (
    CREATE_MACHINES_INDEXES_SQL,
    CREATE_MACHINES_TABLE_SQL,
    CREATE_ONBOARDING_SESSIONS_INDEXES_SQL,
    CREATE_ONBOARDING_SESSIONS_TABLE_SQL,
    CREATE_PLAYBOOK_ENV_VARS_INDEX_SQL,
    CREATE_PLAYBOOK_TOOL_ENV_VARS_TABLE_SQL,
    CREATE_PLAYBOOK_TOOLS_INDEXES_SQL,
    CREATE_PLAYBOOK_TOOLS_TABLE_SQL,
    CREATE_PLAYBOOK_TOOLS_UPDATED_AT_TRIGGER_SQL,
    CREATE_SESSIONS_INDEX_SQL,
    CREATE_SESSIONS_TABLE_SQL,
    CREATE_SYNC_JOBS_INDEXES_SQL,
    CREATE_SYNC_JOBS_TABLE_SQL,
    CREATE_USERS_INDEX_SQL,
    CREATE_USERS_TABLE_SQL,
)

TESTS_DIR = Path(__file__).resolve().parent.parent
TEST_DATA_DIR = TESTS_DIR / "data"


def _prepare_playbook_sqlite(db_path: Path) -> sqlite3.Connection:
    TEST_DATA_DIR.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        try:
            db_path.unlink()
        except PermissionError:
            pass
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON;")
    # Autocommit evita conflitos entre a connection da fixture e os
    # BEGIN/COMMIT/ROLLBACK explícitos do PlaybookToolsRepository quando
    # a mesma connection é passada por parâmetro.
    connection.isolation_level = None
    # TODAS as tabelas do app (users + sync/playbook/machines)
    connection.execute(CREATE_USERS_TABLE_SQL)
    connection.execute(CREATE_SESSIONS_TABLE_SQL)
    connection.execute(CREATE_MACHINES_TABLE_SQL)
    connection.execute(CREATE_ONBOARDING_SESSIONS_TABLE_SQL)
    connection.execute(CREATE_SYNC_JOBS_TABLE_SQL)
    connection.execute(CREATE_PLAYBOOK_TOOLS_TABLE_SQL)
    connection.execute(CREATE_PLAYBOOK_TOOL_ENV_VARS_TABLE_SQL)
    connection.execute(CREATE_USERS_INDEX_SQL)
    connection.execute(CREATE_SESSIONS_INDEX_SQL)
    connection.executescript(CREATE_MACHINES_INDEXES_SQL)
    connection.executescript(CREATE_ONBOARDING_SESSIONS_INDEXES_SQL)
    connection.executescript(CREATE_SYNC_JOBS_INDEXES_SQL)
    connection.executescript(CREATE_PLAYBOOK_TOOLS_INDEXES_SQL)
    connection.execute(CREATE_PLAYBOOK_ENV_VARS_INDEX_SQL)
    connection.execute(CREATE_PLAYBOOK_TOOLS_UPDATED_AT_TRIGGER_SQL)
    connection.commit()
    return connection


@pytest.fixture()
def playbook_sqlite(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[sqlite3.Connection]:
    db_path = TEST_DATA_DIR / f"test_playbook_{uuid4().hex}.db"
    monkeypatch.setattr("app.database.DB_PATH", db_path)
    conn = _prepare_playbook_sqlite(db_path)
    try:
        yield conn
    finally:
        conn.close()
        if db_path.exists():
            try:
                db_path.unlink()
            except PermissionError:
                pass
