from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import closing
from typing import Any

from app.auth.security import parse_datetime, utcnow
from app.database import get_connection


class TestRunRecord(dict[str, Any]):
    __test__ = False  # nome começa com "Test": evita o pytest tentar coletar


def _serialize(row: dict[str, Any]) -> TestRunRecord:
    data = TestRunRecord(row)
    parsed = parse_datetime(data.get("created_at"))
    if parsed is not None:
        data["created_at"] = parsed.isoformat()
    try:
        data["skipped"] = json.loads(data.get("skipped") or "[]")
    except Exception:
        data["skipped"] = []
    return data


class TestRunRepository:
    __test__ = False

    def __init__(self, connection: sqlite3.Connection | None = None) -> None:
        self._connection = connection

    def _ctx_connection(self) -> closing[sqlite3.Connection]:
        return closing(self._connection or get_connection())

    def create(
        self, *, name: str, notes: str | None, user_id: int, machine_count: int
    ) -> TestRunRecord:
        run_id = f"run_{uuid.uuid4().hex[:12]}"
        with self._ctx_connection() as connection:
            connection.execute(
                """
                INSERT INTO test_runs (id, name, notes, created_by_user_id, machine_count, skipped, created_at)
                VALUES (?, ?, ?, ?, ?, '[]', ?)
                """,
                (run_id, name, notes, int(user_id), int(machine_count), utcnow().isoformat()),
            )
            connection.commit()
        loaded = self.get(run_id)
        if loaded is None:
            raise RuntimeError("Falha ao criar a rodada de teste.")
        return loaded

    def set_skipped(self, run_id: str, skipped: list[dict[str, Any]]) -> None:
        with self._ctx_connection() as connection:
            connection.execute(
                "UPDATE test_runs SET skipped = ? WHERE id = ?",
                (json.dumps(skipped, ensure_ascii=False), run_id),
            )
            connection.commit()

    def get(self, run_id: str) -> TestRunRecord | None:
        with self._ctx_connection() as connection:
            row = connection.execute(
                "SELECT * FROM test_runs WHERE id = ?", (run_id,)
            ).fetchone()
        return _serialize(dict(row)) if row is not None else None

    def list_all(self) -> list[TestRunRecord]:
        with self._ctx_connection() as connection:
            rows = connection.execute(
                "SELECT * FROM test_runs ORDER BY created_at DESC"
            ).fetchall()
        return [_serialize(dict(r)) for r in rows]
