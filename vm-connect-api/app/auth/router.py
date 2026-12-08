from __future__ import annotations

import logging
import re
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.auth.service import (
    AuthService,
    DuplicateSiapeError,
    InvalidCredentialsError,
    UnauthenticatedError,
    get_auth_service,
)

AuthServiceDependency = Annotated[AuthService, Depends(get_auth_service)]
from app.schemas import (
    LoginRequest,
    MessageResponse,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
_bearer_scheme = HTTPBearer(auto_error=False)

_SIAPE_PATTERN = re.compile(r"^\d{3,}$")
_PASSWORD_PATTERN = re.compile(r"^\S{8,}$")

_AUTHENTICATION_FAILED_MESSAGE = "SIAPE ou senha invalidos."
_UNAUTHENTICATED_MESSAGE = "Sessao invalida ou expirada."


def _bearer_token_from_header(authorization: str | None) -> str:
    if not authorization:
        return ""
    parts = authorization.strip().split()
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    if len(parts) == 1:
        return parts[0].strip()
    return ""


def _extract_token(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None,
) -> str:
    if credentials:
        return credentials.credentials
    auth_header = request.headers.get("authorization") or request.headers.get("Authorization")
    if auth_header:
        return _bearer_token_from_header(auth_header)
    cookie_value = request.cookies.get("sync_session") or ""
    return cookie_value.strip()


def _validate_register_input(payload: RegisterRequest) -> None:
    if not _SIAPE_PATTERN.match(payload.siape):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=[
                {
                    "type": "value_error",
                    "loc": ["body", "siape"],
                    "msg": "SIAPE invalido.",
                    "input": payload.siape,
                }
            ],
        )
    if not _PASSWORD_PATTERN.match(payload.senha):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=[
                {
                    "type": "value_error",
                    "loc": ["body", "senha"],
                    "msg": "Senha invalida.",
                    "input": "*" * len(payload.senha),
                }
            ],
        )


def _validate_login_input(payload: LoginRequest) -> None:
    if not _SIAPE_PATTERN.match(payload.siape):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_AUTHENTICATION_FAILED_MESSAGE,
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not _PASSWORD_PATTERN.match(payload.senha):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_AUTHENTICATION_FAILED_MESSAGE,
            headers={"WWW-Authenticate": "Bearer"},
        )


def _me_logout_token(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> str:
    return _extract_token(request, credentials)


TokenDependency = Annotated[str, Depends(_me_logout_token)]


async def require_authenticated_user(
    token: TokenDependency,
    service: AuthServiceDependency,
) -> UserResponse:
    try:
        return service.get_authenticated_user(token)
    except UnauthenticatedError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_UNAUTHENTICATED_MESSAGE,
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("auth.require_user.failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=_UNAUTHENTICATED_MESSAGE,
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_409_CONFLICT: {"model": MessageResponse},
    },
)
def register(payload: RegisterRequest, service: AuthServiceDependency) -> UserResponse:
    _validate_register_input(payload)
    try:
        result = service.register(payload)
    except DuplicateSiapeError as exc:
        logger.warning("register.duplicate_siape siape=%s", payload.siape)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("register.failed siape=%s nome_len=%s", payload.siape, len(payload.nome))
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha ao criar usuario.",
        ) from exc
    logger.info("register.success siape=%s id=%s", payload.siape, result.id)
    return result


@router.post(
    "/login",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": MessageResponse},
    },
)
def login(payload: LoginRequest, service: AuthServiceDependency) -> TokenResponse:
    _validate_login_input(payload)
    try:
        result = service.login(payload)
    except InvalidCredentialsError as exc:
        logger.warning("login.invalid_credentials siape=%s", payload.siape)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except Exception as exc:
        logger.exception("login.failed siape=%s", payload.siape)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha ao autenticar usuario.",
        ) from exc
    logger.info("login.success siape=%s", payload.siape)
    return result


@router.get(
    "/me",
    response_model=UserResponse,
    status_code=status.HTTP_200_OK,
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": MessageResponse},
    },
)
def me(
    token: TokenDependency,
    service: AuthServiceDependency,
) -> UserResponse:
    try:
        return service.get_authenticated_user(token)
    except UnauthenticatedError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_UNAUTHENTICATED_MESSAGE,
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except Exception as exc:
        logger.exception("me.failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha ao obter sessao.",
        ) from exc


@router.post(
    "/logout",
    response_model=MessageResponse,
    status_code=status.HTTP_200_OK,
)
def logout(
    token: TokenDependency,
    service: AuthServiceDependency,
) -> MessageResponse:
    try:
        service.logout(token)
    except Exception as exc:
        logger.exception("logout.failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha ao encerrar sessao.",
        ) from exc
    return MessageResponse(message="Sessao encerrada com sucesso.")
