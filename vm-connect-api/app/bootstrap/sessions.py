from __future__ import annotations

import logging
import secrets
import sqlite3
import uuid as uuid_lib
from datetime import datetime, timedelta, timezone
from typing import Any

from app.database import get_connection

logger = logging.getLogger(__name__)

DEFAULT_SESSION_TTL_MINUTES = 30
_SESSION_TOKEN_BYTES = 48

_ONBOARDING_STATUSES = {"pending", "completed", "expired", "used"}


def _now_iso_utc() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")


def _parse_dt(raw: Any) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.replace(tzinfo=None) if raw.tzinfo else raw
    try:
        parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except Exception:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _serialize_session(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "session_id": str(row["session_id"]),
        "session_token": str(row["session_token"]),
        "created_by_user_id": int(row["created_by_user_id"]),
        "machine_uuid": str(row["machine_uuid"]) if row["machine_uuid"] else None,
        "status": str(row["status"]),
        "expires_at": _parse_dt(row["expires_at"]),
        "completed_at": _parse_dt(row["completed_at"]),
        "created_at": _parse_dt(row["created_at"]),
        "updated_at": _parse_dt(row["updated_at"]),
    }


def _generate_session_id() -> str:
    return str(uuid_lib.uuid4())


def _generate_session_token() -> str:
    return secrets.token_urlsafe(_SESSION_TOKEN_BYTES)


class OnboardingSessionNotFoundError(Exception):
    pass


class OnboardingSessionExpiredError(Exception):
    pass


class OnboardingSessionTokenMismatchError(Exception):
    pass


class OnboardingSessionAlreadyCompletedError(Exception):
    pass


class OnboardingSessionRepository:
    def __init__(self, connection: sqlite3.Connection | None = None) -> None:
        self._conn = connection or get_connection()

    def _new_connection(self) -> sqlite3.Connection:
        self._conn.close()
        self._conn = get_connection()
        return self._conn

    def create_session(
        self,
        *,
        created_by_user_id: int,
        ttl_minutes: int = DEFAULT_SESSION_TTL_MINUTES,
    ) -> dict[str, Any]:
        session_id = _generate_session_id()
        session_token = _generate_session_token()
        expires_at = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(
            minutes=ttl_minutes
        )
        now = _now_iso_utc()
        with self._conn:
            cursor = self._conn.execute(
                """
                INSERT INTO onboarding_sessions (
                    session_id,
                    session_token,
                    created_by_user_id,
                    status,
                    expires_at,
                    created_at,
                    updated_at
                ) VALUES (?, ?, ?, 'pending', ?, ?, ?)
                """,
                (
                    session_id,
                    session_token,
                    int(created_by_user_id),
                    expires_at.isoformat(timespec="seconds"),
                    now,
                    now,
                ),
            )
            pk = cursor.lastrowid
            row = self._conn.execute(
                "SELECT * FROM onboarding_sessions WHERE id = ?",
                (pk,),
            ).fetchone()
        if row is None:
            raise RuntimeError("Falha ao criar sessao de onboarding.")
        return _serialize_session(row)

    def find_by_session_id(self, session_id: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM onboarding_sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        if row is None:
            return None
        return _serialize_session(row)

    def find_by_token(self, session_token: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM onboarding_sessions WHERE session_token = ?",
            (session_token,),
        ).fetchone()
        if row is None:
            return None
        return _serialize_session(row)

    def mark_expired_if_needed(self, session: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        if session["status"] not in _ONBOARDING_STATUSES - {"expired"}:
            return session
        expires_at = session["expires_at"]
        if isinstance(expires_at, datetime) and expires_at <= now and session["status"] in {
            "pending",
            "used",
        }:
            now_ts = _now_iso_utc()
            with self._conn:
                self._conn.execute(
                    "UPDATE onboarding_sessions SET status = 'expired', updated_at = ? WHERE id = ?",
                    (now_ts, int(session["id"])),
                )
            updated = self.find_by_session_id(session["session_id"])
            if updated:
                return updated
        return session

    def _set_machine_completed(
        self, session: dict[str, Any], machine_uuid: str
    ) -> dict[str, Any]:
        now_ts = _now_iso_utc()
        with self._conn:
            self._conn.execute(
                """
                UPDATE onboarding_sessions
                SET status = 'completed',
                    machine_uuid = ?,
                    completed_at = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (machine_uuid, now_ts, now_ts, int(session["id"])),
            )
        updated = self.find_by_session_id(str(session["session_id"]))
        if updated is None:
            raise RuntimeError("Falha ao atualizar sessao de onboarding apos completar.")
        return updated

    def complete_session(
        self,
        *,
        session_id: str,
        session_token: str,
        machine_uuid: str,
    ) -> dict[str, Any]:
        session = self.find_by_session_id(session_id)
        if session is None:
            raise OnboardingSessionNotFoundError("Sessao de onboarding nao encontrada.")
        if session["session_token"] != session_token:
            raise OnboardingSessionTokenMismatchError(
                "Token da sessao de onboarding nao confere."
            )
        session = self.mark_expired_if_needed(session)
        if session["status"] == "expired":
            raise OnboardingSessionExpiredError("Sessao de onboarding expirada.")
        if session["status"] in {"completed", "used"}:
            raise OnboardingSessionAlreadyCompletedError(
                "Sessao de onboarding ja foi concluida."
            )
        return self._set_machine_completed(session, machine_uuid)

    def attach_existing_machine(
        self, *, session_id: str, machine_uuid: str
    ) -> dict[str, Any]:
        session = self.find_by_session_id(session_id)
        if session is None:
            raise OnboardingSessionNotFoundError("Sessao de onboarding nao encontrada.")
        session = self.mark_expired_if_needed(session)
        if session["status"] == "expired":
            raise OnboardingSessionExpiredError("Sessao de onboarding expirada.")
        if session["status"] in {"completed", "used"}:
            if str(session.get("machine_uuid") or "") == machine_uuid:
                return session
            raise OnboardingSessionAlreadyCompletedError(
                "Sessao de onboarding ja foi concluida."
            )
        return self._set_machine_completed(session, machine_uuid)


class OnboardingSessionService:
    def __init__(self, repository: OnboardingSessionRepository | None = None) -> None:
        self.repository = repository or OnboardingSessionRepository()

    def create(self, *, user_id: int, ttl_minutes: int = DEFAULT_SESSION_TTL_MINUTES):
        return self.repository.create_session(
            created_by_user_id=user_id,
            ttl_minutes=ttl_minutes,
        )

    def get_status(self, *, session_id: str, user_id: int | None = None):
        session = self.repository.find_by_session_id(session_id)
        if session is None:
            raise OnboardingSessionNotFoundError("Sessao de onboarding nao encontrada.")
        session = self.repository.mark_expired_if_needed(session)
        if user_id is not None and int(session["created_by_user_id"]) != int(user_id):
            raise OnboardingSessionNotFoundError("Sessao de onboarding nao encontrada.")
        return session

    def complete(self, *, session_id: str, session_token: str, machine_uuid: str):
        return self.repository.complete_session(
            session_id=session_id,
            session_token=session_token,
            machine_uuid=machine_uuid,
        )

    def attach_existing_machine(
        self, *, session_id: str, user_id: int, machine_uuid: str
    ):
        self.get_status(session_id=session_id, user_id=user_id)
        return self.repository.attach_existing_machine(
            session_id=session_id,
            machine_uuid=machine_uuid,
        )
