from __future__ import annotations

from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from typing import Any

from passlib.context import CryptContext

DEFAULT_SESSION_TTL_HOURS = 8
_BCRYPT_CONTEXT = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(password: str) -> str:
    return _BCRYPT_CONTEXT.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _BCRYPT_CONTEXT.verify(password, password_hash)
    except Exception:
        return False


def generate_session_token() -> str:
    return token_urlsafe(48)


def session_expires_at(ttl_hours: int = DEFAULT_SESSION_TTL_HOURS) -> datetime:
    return datetime.now(timezone.utc) + timedelta(hours=ttl_hours)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def parse_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None
