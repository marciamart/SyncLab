from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Iterator

import pytest

from app.auth.repository import SessionRepository, UserRepository
from app.auth.security import utcnow
from app.database import (
    CREATE_SESSIONS_INDEX_SQL,
    CREATE_SESSIONS_TABLE_SQL,
    CREATE_USERS_INDEX_SQL,
    CREATE_USERS_TABLE_SQL,
)

TEST_DB_DIR = Path(__file__).resolve().parent / "data"
TEST_DB_PATH = TEST_DB_DIR / "test_app.db"


def _prepare_sqlite_connection(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON;")
    return connection


@pytest.fixture()
def sqlite_connection(monkeypatch: pytest.MonkeyPatch) -> Iterator[sqlite3.Connection]:
    monkeypatch.setattr("app.database.DB_PATH", TEST_DB_PATH)
    connection = _prepare_sqlite_connection(TEST_DB_PATH)

    try:
        connection.execute(CREATE_USERS_TABLE_SQL)
        connection.execute(CREATE_USERS_INDEX_SQL)
        connection.execute(CREATE_SESSIONS_TABLE_SQL)
        connection.execute(CREATE_SESSIONS_INDEX_SQL)
        connection.commit()
        yield connection
    finally:
        connection.close()
        if TEST_DB_PATH.exists():
            TEST_DB_PATH.unlink()


@pytest.fixture()
def user_repository(sqlite_connection: sqlite3.Connection) -> UserRepository:
    return UserRepository(connection=sqlite_connection)


@pytest.fixture()
def session_repository(sqlite_connection: sqlite3.Connection) -> SessionRepository:
    return SessionRepository(connection=sqlite_connection)


class TestUserRepository:
    def test_create_and_find_by_siape(
        self, user_repository: UserRepository, sqlite_connection: sqlite3.Connection
    ) -> None:
        user_repository.create_user(nome="Administrador", siape="12345", password_hash="hash")
        sqlite_connection.commit()

        found = user_repository.find_by_siape("12345")
        assert found is not None
        assert found["nome"] == "Administrador"
        assert found["siape"] == "12345"

    def test_exists_by_siape(self, user_repository: UserRepository) -> None:
        user_repository.create_user(nome="Administrador", siape="54321", password_hash="hash")
        assert user_repository.exists_by_siape("54321")
        assert not user_repository.exists_by_siape("99999")


class TestSessionRepository:
    def test_find_valid_session_considers_expiration(
        self,
        user_repository: UserRepository,
        session_repository: SessionRepository,
        sqlite_connection: sqlite3.Connection,
    ) -> None:
        user_id = user_repository.create_user(nome="Usuário", siape="11111", password_hash="hash")
        sqlite_connection.commit()
        token = "token-valido"
        session_repository.create_session(
            user_id=user_id, token=token, expires_at=utcnow()
        )
        sqlite_connection.commit()

        assert session_repository.find_valid_session(token) is None

    def test_revoked_session_is_invalid(
        self,
        user_repository: UserRepository,
        session_repository: SessionRepository,
        sqlite_connection: sqlite3.Connection,
    ) -> None:
        from app.auth.security import session_expires_at

        user_id = user_repository.create_user(nome="Usuário", siape="22222", password_hash="hash")
        sqlite_connection.commit()
        token = "token-revogado"
        session_repository.create_session(
            user_id=user_id, token=token, expires_at=session_expires_at()
        )
        sqlite_connection.commit()

        session_repository.revoke_session(token)
        sqlite_connection.commit()

        assert session_repository.find_valid_session(token) is None

    def test_valid_session_is_returned(
        self,
        user_repository: UserRepository,
        session_repository: SessionRepository,
        sqlite_connection: sqlite3.Connection,
    ) -> None:
        from app.auth.security import session_expires_at

        user_id = user_repository.create_user(nome="Usuário", siape="33333", password_hash="hash")
        sqlite_connection.commit()
        token = "token-ok"
        session_repository.create_session(
            user_id=user_id, token=token, expires_at=session_expires_at()
        )
        sqlite_connection.commit()

        session = session_repository.find_valid_session(token)
        assert session is not None
        assert int(session["user_id"]) == user_id
