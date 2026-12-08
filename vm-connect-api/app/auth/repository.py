from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime
from typing import Any

from app.database import get_connection
from app.auth.security import parse_datetime, utcnow


class UserRecord(dict[str, Any]):
    pass


class SessionRecord(dict[str, Any]):
    pass


class UserRepository:
    def __init__(self, connection: sqlite3.Connection | None = None) -> None:
        self._connection = connection

    def _get_connection(self) -> sqlite3.Connection:
        return self._connection or get_connection()

    def create_user(self, nome: str, siape: str, password_hash: str) -> int:
        with closing(self._get_connection()) if self._connection is None else _noop_closing(
            self._get_connection()
        ) as connection:
            now = utcnow().isoformat()
            cursor = connection.execute(
                """
                INSERT INTO users (nome, siape, password_hash, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (nome, siape, password_hash, now, now),
            )
            connection.commit()
            return int(cursor.lastrowid)

    def find_by_siape(self, siape: str) -> UserRecord | None:
        with closing(self._get_connection()) if self._connection is None else _noop_closing(
            self._get_connection()
        ) as connection:
            row = connection.execute(
                """
                SELECT id, nome, siape, password_hash, created_at, updated_at
                FROM users
                WHERE siape = ?
                """,
                (siape,),
            ).fetchone()
            if row is None:
                return None
            return _serialize_user(dict(row))

    def find_by_id(self, user_id: int) -> UserRecord | None:
        with closing(self._get_connection()) if self._connection is None else _noop_closing(
            self._get_connection()
        ) as connection:
            row = connection.execute(
                """
                SELECT id, nome, siape, password_hash, created_at, updated_at
                FROM users
                WHERE id = ?
                """,
                (user_id,),
            ).fetchone()
            if row is None:
                return None
            return _serialize_user(dict(row))

    def exists_by_siape(self, siape: str) -> bool:
        with closing(self._get_connection()) if self._connection is None else _noop_closing(
            self._get_connection()
        ) as connection:
            row = connection.execute(
                "SELECT 1 AS exists_flag FROM users WHERE siape = ? LIMIT 1",
                (siape,),
            ).fetchone()
            return row is not None

    def list_all_user_ids(self) -> list[int]:
        with closing(self._get_connection()) if self._connection is None else _noop_closing(
            self._get_connection()
        ) as connection:
            rows = connection.execute("SELECT id FROM users ORDER BY id ASC").fetchall()
            return [int(r["id"]) for r in rows]


class SessionRepository:
    def __init__(self, connection: sqlite3.Connection | None = None) -> None:
        self._connection = connection

    def _get_connection(self) -> sqlite3.Connection:
        return self._connection or get_connection()

    def create_session(self, user_id: int, token: str, expires_at: datetime) -> int:
        with closing(self._get_connection()) if self._connection is None else _noop_closing(
            self._get_connection()
        ) as connection:
            cursor = connection.execute(
                """
                INSERT INTO sessions (user_id, token, expires_at)
                VALUES (?, ?, ?)
                """,
                (user_id, token, expires_at.isoformat()),
            )
            connection.commit()
            return int(cursor.lastrowid)

    def find_valid_session(self, token: str) -> SessionRecord | None:
        with closing(self._get_connection()) if self._connection is None else _noop_closing(
            self._get_connection()
        ) as connection:
            row = connection.execute(
                """
                SELECT id, user_id, token, expires_at, created_at, revoked_at
                FROM sessions
                WHERE token = ?
                LIMIT 1
                """,
                (token,),
            ).fetchone()
            if row is None:
                return None
            record = _serialize_session(dict(row))
            if record["revoked_at"] is not None:
                return None
            expires_at = record["expires_at"]
            if expires_at is None or expires_at < utcnow():
                return None
            return record

    def revoke_session(self, token: str) -> None:
        with closing(self._get_connection()) if self._connection is None else _noop_closing(
            self._get_connection()
        ) as connection:
            connection.execute(
                """
                UPDATE sessions
                SET revoked_at = ?
                WHERE token = ? AND revoked_at IS NULL
                """,
                (utcnow().isoformat(), token),
            )
            connection.commit()


class _noop_closing:
    def __init__(self, thing: Any) -> None:
        self._thing = thing

    def __enter__(self) -> Any:
        return self._thing

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


def _safe_parse_datetime(value: Any, fallback: datetime | None = None) -> datetime | None:
    if value is None:
        return fallback
    if isinstance(value, datetime):
        return value
    parsed = parse_datetime(value)
    if isinstance(parsed, datetime):
        return parsed
    return fallback


def _serialize_user(row: dict[str, Any]) -> UserRecord:
    now = utcnow()
    return UserRecord(
        id=row["id"],
        nome=row["nome"],
        siape=row["siape"],
        password_hash=row["password_hash"],
        created_at=_safe_parse_datetime(row["created_at"], fallback=now),
        updated_at=_safe_parse_datetime(row["updated_at"], fallback=now),
    )


def _serialize_session(row: dict[str, Any]) -> SessionRecord:
    now = utcnow()
    return SessionRecord(
        id=row["id"],
        user_id=row["user_id"],
        token=row["token"],
        expires_at=_safe_parse_datetime(row["expires_at"], fallback=now),
        created_at=_safe_parse_datetime(row["created_at"], fallback=now),
        revoked_at=_safe_parse_datetime(row["revoked_at"], fallback=None),
    )
