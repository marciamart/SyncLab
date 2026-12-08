from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import Depends

from app.auth.repository import SessionRepository, UserRepository
from app.auth.security import (
    DEFAULT_SESSION_TTL_HOURS,
    generate_session_token,
    hash_password,
    parse_datetime,
    session_expires_at,
    utcnow,
    verify_password,
)
from app.schemas import LoginRequest, RegisterRequest, TokenResponse, UserResponse


def get_user_repository() -> UserRepository:
    return UserRepository()


def get_session_repository() -> SessionRepository:
    return SessionRepository()


def get_auth_service(
    user_repository: Annotated[UserRepository, Depends(get_user_repository)],
    session_repository: Annotated[SessionRepository, Depends(get_session_repository)],
) -> AuthService:
    return AuthService(
        user_repository=user_repository,
        session_repository=session_repository,
    )


class InvalidCredentialsError(Exception):
    pass


class DuplicateSiapeError(Exception):
    pass


class UnauthenticatedError(Exception):
    pass


class AuthService:
    def __init__(
        self,
        user_repository: UserRepository | None = None,
        session_repository: SessionRepository | None = None,
    ) -> None:
        self.user_repository = user_repository or UserRepository()
        self.session_repository = session_repository or SessionRepository()


    def register(self, payload: RegisterRequest) -> UserResponse:
        if self.user_repository.exists_by_siape(payload.siape):
            raise DuplicateSiapeError("SIAPE ja cadastrado.")

        password_hash = hash_password(payload.senha)
        user_id = self.user_repository.create_user(
            nome=payload.nome,
            siape=payload.siape,
            password_hash=password_hash,
        )
        created = self.user_repository.find_by_id(user_id)
        if created is None:
            raise RuntimeError("Falha ao recuperar usuario criado.")
        return _to_user_response(created)

    def login(self, payload: LoginRequest) -> TokenResponse:
        user = self.user_repository.find_by_siape(payload.siape)
        if user is None:
            raise InvalidCredentialsError("SIAPE ou senha invalidos.")
        if not verify_password(payload.senha, str(user["password_hash"])):
            raise InvalidCredentialsError("SIAPE ou senha invalidos.")

        token = generate_session_token()
        expires_at = session_expires_at(DEFAULT_SESSION_TTL_HOURS)
        self.session_repository.create_session(
            user_id=int(user["id"]),
            token=token,
            expires_at=expires_at,
        )
        return TokenResponse(access_token=token, expires_at=expires_at)

    def get_authenticated_user(self, token: str) -> UserResponse:
        if not token:
            raise UnauthenticatedError("Sessao invalida.")
        session = self.session_repository.find_valid_session(token)
        if session is None:
            raise UnauthenticatedError("Sessao invalida ou expirada.")
        user = self.user_repository.find_by_id(int(session["user_id"]))
        if user is None:
            raise UnauthenticatedError("Usuario nao encontrado.")
        return _to_user_response(user)

    def logout(self, token: str) -> None:
        if not token:
            return
        self.session_repository.revoke_session(token)


def _coerce_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    parsed = parse_datetime(value)
    if isinstance(parsed, datetime):
        return parsed
    fallback = utcnow()
    return fallback


def _to_user_response(record: dict[str, Any]) -> UserResponse:
    return UserResponse(
        id=int(record["id"]),
        nome=str(record["nome"]),
        siape=str(record["siape"]),
        created_at=_coerce_datetime(record["created_at"]),
    )
