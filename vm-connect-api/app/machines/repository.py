from __future__ import annotations

import sqlite3
import uuid
from contextlib import closing
from datetime import datetime
from typing import Any

from app.database import get_connection
from app.auth.security import parse_datetime, utcnow


class MachineRecord(dict[str, Any]):
    pass


class MachineRepository:
    def __init__(self, connection: sqlite3.Connection | None = None) -> None:
        self._connection = connection

    def _get_connection(self) -> sqlite3.Connection:
        return self._connection or get_connection()

    def create_machine(
        self,
        *,
        machine_uuid: str,
        hostname: str,
        ip: str,
        mac_address: str,
        operating_system: str,
        os_version: str,
        ansible_ready: bool = True,
        bootstrap_completed: bool = True,
    ) -> int:
        now = utcnow().isoformat()
        with self._ctx_connection() as connection:
            cursor = connection.execute(
                """
                INSERT INTO machines (
                    machine_uuid,
                    hostname,
                    ip,
                    mac_address,
                    operating_system,
                    os_version,
                    ansible_ready,
                    bootstrap_completed,
                    last_seen,
                    created_at,
                    updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    machine_uuid,
                    hostname,
                    ip,
                    mac_address,
                    operating_system,
                    os_version,
                    1 if ansible_ready else 0,
                    1 if bootstrap_completed else 0,
                    now,
                    now,
                    now,
                ),
            )
            connection.commit()
            return int(cursor.lastrowid)

    def find_by_uuid(self, machine_uuid: str) -> MachineRecord | None:
        with self._ctx_connection() as connection:
            row = connection.execute(
                """
                SELECT id, machine_uuid, hostname, ip, mac_address, operating_system,
                       os_version, ansible_ready, bootstrap_completed, last_seen,
                       created_at, updated_at
                FROM machines
                WHERE machine_uuid = ?
                LIMIT 1
                """,
                (machine_uuid,),
            ).fetchone()
            if row is None:
                return None
            return _serialize_machine(dict(row))

    def find_by_mac(self, mac_address: str) -> MachineRecord | None:
        if not mac_address or not str(mac_address).strip():
            return None
        target = str(mac_address).strip().lower()
        with self._ctx_connection() as connection:
            row = connection.execute(
                """
                SELECT id, machine_uuid, hostname, ip, mac_address, operating_system,
                       os_version, ansible_ready, bootstrap_completed, last_seen,
                       created_at, updated_at
                FROM machines
                WHERE lower(mac_address) = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (target,),
            ).fetchone()
            if row is None:
                return None
            return _serialize_machine(dict(row))

    def upsert_machine(
        self,
        *,
        machine_uuid: str,
        hostname: str,
        ip: str,
        mac_address: str,
        operating_system: str,
        os_version: str,
        ansible_ready: bool = True,
        bootstrap_completed: bool = True,
    ) -> tuple[int, str]:
        if not machine_uuid:
            raise ValueError("machine_uuid e obrigatorio para upsert")
        existing = self.find_by_uuid(machine_uuid)
        if existing is None and mac_address:
            existing = self.find_by_mac(mac_address)
        now = utcnow().isoformat()
        if existing is None:
            row_id = self.create_machine(
                machine_uuid=machine_uuid,
                hostname=hostname,
                ip=ip,
                mac_address=mac_address,
                operating_system=operating_system,
                os_version=os_version,
                ansible_ready=ansible_ready,
                bootstrap_completed=bootstrap_completed,
            )
            return row_id, machine_uuid
        final_uuid = str(existing["machine_uuid"])
        with self._ctx_connection() as connection:
            connection.execute(
                """
                UPDATE machines
                SET hostname = ?,
                    ip = ?,
                    mac_address = ?,
                    operating_system = ?,
                    os_version = ?,
                    ansible_ready = ?,
                    bootstrap_completed = ?,
                    last_seen = COALESCE(last_seen, ?),
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    hostname,
                    ip,
                    mac_address,
                    operating_system,
                    os_version,
                    1 if ansible_ready else 0,
                    1 if bootstrap_completed else 0,
                    now,
                    now,
                    int(existing["id"]),
                ),
            )
            connection.commit()
        return int(existing["id"]), final_uuid

    def find_by_id(self, machine_id: int) -> MachineRecord | None:
        with self._ctx_connection() as connection:
            row = connection.execute(
                """
                SELECT id, machine_uuid, hostname, ip, mac_address, operating_system,
                       os_version, ansible_ready, bootstrap_completed, last_seen,
                       created_at, updated_at
                FROM machines
                WHERE id = ?
                LIMIT 1
                """,
                (machine_id,),
            ).fetchone()
            if row is None:
                return None
            return _serialize_machine(dict(row))

    def list_all(self) -> list[MachineRecord]:
        with self._ctx_connection() as connection:
            rows = connection.execute(
                """
                SELECT id, machine_uuid, hostname, ip, mac_address, operating_system,
                       os_version, ansible_ready, bootstrap_completed, last_seen,
                       created_at, updated_at
                FROM machines
                ORDER BY hostname ASC, created_at DESC
                """
            ).fetchall()
        return [_serialize_machine(dict(row)) for row in rows]

    def update_heartbeat(
        self,
        *,
        machine_uuid: str,
        hostname: str,
        ip: str,
        mac_address: str,
        operating_system: str,
        os_version: str,
        heartbeat_ts: datetime | None = None,
    ) -> MachineRecord | None:
        last_seen = (heartbeat_ts or utcnow()).isoformat()
        updated_at = utcnow().isoformat()
        with self._ctx_connection() as connection:
            cursor = connection.execute(
                """
                UPDATE machines
                SET hostname = ?,
                    ip = ?,
                    mac_address = ?,
                    operating_system = ?,
                    os_version = ?,
                    last_seen = ?,
                    updated_at = ?,
                    ansible_ready = 1,
                    bootstrap_completed = 1
                WHERE machine_uuid = ?
                """,
                (
                    hostname,
                    ip,
                    mac_address,
                    operating_system,
                    os_version,
                    last_seen,
                    updated_at,
                    machine_uuid,
                ),
            )
            connection.commit()
        if cursor.rowcount == 0:
            return None
        return self.find_by_uuid(machine_uuid)

    def _ctx_connection(self):
        if self._connection is None:
            return closing(self._get_connection())
        return _noop_closing(self._get_connection())


class _noop_closing:
    def __init__(self, thing: Any) -> None:
        self._thing = thing

    def __enter__(self) -> Any:
        return self._thing

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


def _safe_int_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return bool(int(value)) if value is not None else False


def _serialize_machine(row: dict[str, Any]) -> MachineRecord:
    now = utcnow()
    created_at = _safe_parse_datetime(row.get("created_at"), now)
    updated_at = _safe_parse_datetime(row.get("updated_at"), now)
    last_seen = _safe_parse_datetime(row.get("last_seen"), None)
    return MachineRecord(
        id=int(row["id"]),
        machine_uuid=str(row["machine_uuid"]),
        hostname=str(row["hostname"]),
        ip=str(row["ip"]),
        mac_address=str(row["mac_address"]),
        operating_system=str(row["operating_system"]),
        os_version=str(row["os_version"]),
        ansible_ready=_safe_int_bool(row.get("ansible_ready")),
        bootstrap_completed=_safe_int_bool(row.get("bootstrap_completed")),
        last_seen=last_seen,
        created_at=created_at,
        updated_at=updated_at,
    )


def _safe_parse_datetime(value: Any, fallback: datetime | None) -> datetime | None:
    if value is None:
        return fallback
    if isinstance(value, datetime):
        return value
    parsed = parse_datetime(value)
    if isinstance(parsed, datetime):
        return parsed
    return fallback


def generate_machine_uuid() -> str:
    return str(uuid.uuid4())
