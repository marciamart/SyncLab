from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import closing
from typing import Any

from app.database import get_connection
from app.auth.security import parse_datetime, utcnow


class SyncJobRecord(dict[str, Any]):
    pass


_JOB_COLUMNS = (
    "id, sync_uuid, machine_uuid, status, progress, current_task, started_at, "
    "finished_at, execution_time, logs, tool_results, test_run_id, metrics, created_at"
)


def generate_sync_uuid() -> str:
    return f"sync_{uuid.uuid4().hex}"


def _serialize_job(row: dict[str, Any]) -> SyncJobRecord:
    data = SyncJobRecord(row)
    for key in ("started_at", "finished_at", "created_at"):
        value = data.get(key)
        parsed = parse_datetime(value)
        if parsed is not None:
            data[key] = parsed.isoformat()
    execution_time = data.get("execution_time")
    if execution_time is not None:
        try:
            data["execution_time"] = int(execution_time)
        except Exception:
            data["execution_time"] = None
    try:
        progress = int(data.get("progress") or 0)
        data["progress"] = max(0, min(100, progress))
    except Exception:
        data["progress"] = 0
    raw_tool_results = data.get("tool_results")
    if raw_tool_results:
        try:
            data["tool_results"] = json.loads(raw_tool_results)
        except Exception:
            data["tool_results"] = None
    else:
        data["tool_results"] = None
    raw_metrics = data.get("metrics")
    try:
        data["metrics"] = json.loads(raw_metrics) if raw_metrics else {}
    except Exception:
        data["metrics"] = {}
    return data


class SyncJobRepository:
    def __init__(self, connection: sqlite3.Connection | None = None) -> None:
        self._connection = connection

    def _ctx_connection(self) -> closing[sqlite3.Connection]:
        return closing(self._connection or get_connection())

    def create_job(
        self, *, sync_uuid: str, machine_uuid: str, test_run_id: str | None = None
    ) -> SyncJobRecord:
        now = utcnow().isoformat()
        with self._ctx_connection() as connection:
            connection.execute(
                """
                INSERT INTO sync_jobs (
                    sync_uuid,
                    machine_uuid,
                    status,
                    progress,
                    current_task,
                    started_at,
                    finished_at,
                    execution_time,
                    logs,
                    test_run_id,
                    created_at
                ) VALUES (?, ?, 'waiting', 0, NULL, NULL, NULL, NULL, NULL, ?, ?)
                """,
                (sync_uuid, machine_uuid, test_run_id, now),
            )
            connection.commit()
        loaded = self.find_by_sync_uuid(sync_uuid)
        if loaded is None:
            raise RuntimeError("Falha ao criar registro de sincronizacao.")
        return loaded

    def find_by_sync_uuid(self, sync_uuid: str) -> SyncJobRecord | None:
        with self._ctx_connection() as connection:
            row = connection.execute(
                f"""
                SELECT {_JOB_COLUMNS}
                FROM sync_jobs
                WHERE sync_uuid = ?
                LIMIT 1
                """,
                (sync_uuid,),
            ).fetchone()
            if row is None:
                return None
            return _serialize_job(dict(row))

    def find_running_by_machine(self, machine_uuid: str) -> SyncJobRecord | None:
        with self._ctx_connection() as connection:
            row = connection.execute(
                f"""
                SELECT {_JOB_COLUMNS}
                FROM sync_jobs
                WHERE machine_uuid = ? AND status IN ('waiting', 'running')
                ORDER BY started_at DESC NULLS LAST, created_at DESC
                LIMIT 1
                """,
                (machine_uuid,),
            ).fetchone()
            if row is None:
                return None
            return _serialize_job(dict(row))

    def list_by_test_run(self, test_run_id: str) -> list[SyncJobRecord]:
        with self._ctx_connection() as connection:
            rows = connection.execute(
                f"""
                SELECT {_JOB_COLUMNS}
                FROM sync_jobs
                WHERE test_run_id = ?
                ORDER BY created_at, id
                """,
                (test_run_id,),
            ).fetchall()
        return [_serialize_job(dict(row)) for row in rows]

    def set_metrics(self, sync_uuid: str, values: dict[str, Any]) -> None:
        """Mescla `values` no JSON de métricas (chaves existentes são
        sobrescritas, as demais preservadas)."""
        current = self.find_by_sync_uuid(sync_uuid)
        if current is None:
            return
        merged = dict(current.get("metrics") or {})
        merged.update(values)
        with self._ctx_connection() as connection:
            connection.execute(
                "UPDATE sync_jobs SET metrics = ? WHERE sync_uuid = ?",
                (json.dumps(merged, ensure_ascii=False), sync_uuid),
            )
            connection.commit()

    def mark_running(self, sync_uuid: str) -> SyncJobRecord | None:
        now = utcnow().isoformat()
        with self._ctx_connection() as connection:
            connection.execute(
                """
                UPDATE sync_jobs
                SET status = 'running',
                    progress = MAX(progress, 5),
                    started_at = COALESCE(started_at, ?),
                    current_task = COALESCE(current_task, 'Preparando inventario e ambiente')
                WHERE sync_uuid = ?
                """,
                (now, sync_uuid),
            )
            connection.commit()
        return self.find_by_sync_uuid(sync_uuid)

    def update_progress(
        self,
        sync_uuid: str,
        *,
        progress: int | None = None,
        current_task: str | None = None,
        append_logs: str | None = None,
    ) -> SyncJobRecord | None:
        progress_value = max(0, min(99, int(progress))) if progress is not None else None
        with self._ctx_connection() as connection:
            updates: list[str] = []
            params: list[Any] = []
            if progress_value is not None:
                updates.append("progress = MAX(COALESCE(progress,0), ?)")
                params.append(progress_value)
            if current_task is not None:
                updates.append("current_task = ?")
                params.append(current_task)
            if append_logs:
                updates.append("logs = COALESCE(logs, '') || ?")
                params.append(append_logs)
            if not updates:
                return self.find_by_sync_uuid(sync_uuid)
            params.append(sync_uuid)
            connection.execute(
                f"UPDATE sync_jobs SET {', '.join(updates)} WHERE sync_uuid = ?",
                tuple(params),
            )
            connection.commit()
        return self.find_by_sync_uuid(sync_uuid)

    def mark_completed(
        self,
        sync_uuid: str,
        *,
        logs: str | None = None,
        started_at_iso: str | None = None,
        status: str = "completed",
        tool_results: list[dict[str, Any]] | None = None,
    ) -> SyncJobRecord | None:
        """`status` aceita 'completed' (tudo confirmado) ou
        'completed_with_errors' (o Ansible terminou sem erro de conexão, mas
        pelo menos uma ferramenta não foi confirmada instalada na validação
        final — ver app/sync/tool_outcomes.py)."""
        finished_at = utcnow()
        current = self.find_by_sync_uuid(sync_uuid) or {}
        started = parse_datetime(started_at_iso) or parse_datetime(current.get("started_at")) or parse_datetime(current.get("created_at"))
        execution_time_seconds = 0
        if started is not None:
            try:
                execution_time_seconds = max(0, int((finished_at - started).total_seconds()))
            except Exception:
                execution_time_seconds = 0
        finished_at_iso = finished_at.isoformat()
        started_param = None
        if started_at_iso:
            parsed = parse_datetime(started_at_iso)
            if parsed is not None:
                started_param = parsed.isoformat()
        final_started_at = started_param or current.get("started_at") or current.get("created_at")
        final_logs = (logs if logs is not None and len(logs) > 0 else current.get("logs") or "")
        tool_results_json = json.dumps(tool_results, ensure_ascii=False) if tool_results is not None else None
        default_task = (
            "Sincronizacao concluida com sucesso"
            if status == "completed"
            else "Sincronizacao concluida com pendencias — veja o detalhe por ferramenta"
        )
        with self._ctx_connection() as connection:
            connection.execute(
                """
                UPDATE sync_jobs
                SET status = ?,
                    progress = 100,
                    current_task = COALESCE(current_task, ?),
                    started_at = COALESCE(started_at, ?, created_at),
                    finished_at = ?,
                    execution_time = ?,
                    logs = ?,
                    tool_results = COALESCE(?, tool_results)
                WHERE sync_uuid = ?
                """,
                (
                    status,
                    default_task,
                    final_started_at,
                    finished_at_iso,
                    execution_time_seconds,
                    final_logs,
                    tool_results_json,
                    sync_uuid,
                ),
            )
            connection.commit()
        return self.find_by_sync_uuid(sync_uuid)

    def mark_failed(
        self,
        sync_uuid: str,
        *,
        error_message: str,
        logs: str | None = None,
        started_at_iso: str | None = None,
        tool_results: list[dict[str, Any]] | None = None,
    ) -> SyncJobRecord | None:
        finished_at = utcnow()
        current = self.find_by_sync_uuid(sync_uuid) or {}
        started = parse_datetime(started_at_iso) or parse_datetime(current.get("started_at")) or parse_datetime(current.get("created_at"))
        execution_time_seconds = 0
        if started is not None:
            try:
                execution_time_seconds = max(0, int((finished_at - started).total_seconds()))
            except Exception:
                execution_time_seconds = 0
        finished_at_iso = finished_at.isoformat()
        started_param = None
        if started_at_iso:
            parsed = parse_datetime(started_at_iso)
            if parsed is not None:
                started_param = parsed.isoformat()
        final_started_at = started_param or current.get("started_at") or current.get("created_at")
        base_logs = logs if logs is not None and len(logs) > 0 else current.get("logs") or ""
        combined_logs = base_logs
        if error_message:
            suffix = f"\nERROR: {error_message}\n"
            combined_logs = combined_logs + suffix if combined_logs else suffix
        tool_results_json = json.dumps(tool_results, ensure_ascii=False) if tool_results is not None else None
        with self._ctx_connection() as connection:
            connection.execute(
                """
                UPDATE sync_jobs
                SET status = 'failed',
                    progress = COALESCE(progress, 0),
                    current_task = COALESCE(current_task, 'Falha durante a sincronizacao'),
                    started_at = COALESCE(started_at, ?, created_at),
                    finished_at = ?,
                    execution_time = ?,
                    logs = ?,
                    tool_results = COALESCE(?, tool_results)
                WHERE sync_uuid = ?
                """,
                (
                    final_started_at,
                    finished_at_iso,
                    execution_time_seconds,
                    combined_logs,
                    tool_results_json,
                    sync_uuid,
                ),
            )
            connection.commit()
        return self.find_by_sync_uuid(sync_uuid)
