from __future__ import annotations

import base64
import logging
import os
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.auth.router import require_authenticated_user
from app.bootstrap.keys import get_public_key
from app.bootstrap.sessions import (
    DEFAULT_SESSION_TTL_MINUTES,
    OnboardingSessionAlreadyCompletedError,
    OnboardingSessionExpiredError,
    OnboardingSessionNotFoundError,
    OnboardingSessionService,
    OnboardingSessionTokenMismatchError,
)
from app.machines.service import MachineNotFoundError, MachineService
from app.schemas import (
    InventoryFile,
    MessageResponse,
    OnboardingSessionAttachMachineRequest,
    OnboardingSessionCompleteRequest,
    OnboardingSessionCreateResponse,
    OnboardingSessionStatusResponse,
    PublicKeyResponse,
    UserResponse,
)
from app.inventory.generator import inventory_info, write_inventory

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/bootstrap",
    tags=["bootstrap"],
)

BASE_DIR = Path(__file__).resolve().parent.parent.parent
BOOTSTRAP_SCRIPTS_DIR = BASE_DIR / "bootstrap-scripts"


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _to_status_response(session: dict) -> OnboardingSessionStatusResponse:
    return OnboardingSessionStatusResponse(
        session_id=str(session["session_id"]),
        status=str(session["status"]),
        machine_uuid=(str(session["machine_uuid"]) if session.get("machine_uuid") else None),
        expires_at=session["expires_at"],
        completed_at=session.get("completed_at"),
        created_at=session["created_at"],
        updated_at=session["updated_at"],
    )


AGENT_SCRIPT_NAME = "SyncLab-Agent.ps1"


def _agent_script_base64() -> str:
    """SyncLab-Agent.ps1 em base64, para ser embutido no SyncLab-Setup.ps1.

    O agente e a fonte unica de verdade do lado da maquina. Vai em base64 porque
    o setup o recebe como valor de parametro: o conteudo tem aspas, crases e '@'
    que quebrariam qualquer here-string do PowerShell.
    """
    path = BOOTSTRAP_SCRIPTS_DIR / AGENT_SCRIPT_NAME
    if not path.exists():
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"{AGENT_SCRIPT_NAME} nao encontrado no servidor.",
        )
    return base64.b64encode(path.read_bytes()).decode("ascii")


def _interpolate_script(
    content: str,
    *,
    api_base_url: str | None = None,
    session_id: str | None = None,
    session_token: str | None = None,
    agent_b64: str | None = None,
) -> str:
    if agent_b64:
        content = content.replace("${{SYNCLAB_AGENT_B64}}", agent_b64)
    # SYNCLAB_PUBLIC_URL (definida no deploy) vence o valor vindo do navegador:
    # o admin pode abrir o painel por localhost ou pelo tunel, mas as maquinas
    # do laboratorio precisam do endereco do servidor na rede local.
    api_base_url = os.getenv("SYNCLAB_PUBLIC_URL", "").strip() or api_base_url
    if api_base_url:
        content = content.replace(
            "${{SYNCLAB_API_BASE_URL}}",
            api_base_url.rstrip("/"),
        )
    if session_id:
        content = content.replace(
            "${{SYNCLAB_ONBOARDING_SESSION_ID}}",
            session_id,
        )
    if session_token:
        content = content.replace(
            "${{SYNCLAB_ONBOARDING_SESSION_TOKEN}}",
            session_token,
        )
    return content


@router.get(
    "/public-key",
    response_model=PublicKeyResponse,
    responses={
        200: {
            "content": {"text/plain": {}},
            "application/json": {},
        }
    },
)
def get_server_public_key(
    response: Response,
    format: str | None = Query(
        default=None,
        pattern="^(text|json)$",
        description="Formato da resposta: 'text' para chave em linha única, 'json' para estrutura completa.",
    ),
) -> PublicKeyResponse:
    try:
        keypair = get_public_key()
    except Exception as exc:
        logger.exception("bootstrap.public_key.failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha ao carregar chave publica.",
        ) from exc
    if format == "text":
        response.headers["Content-Type"] = "text/plain; charset=utf-8"
        return Response(content=keypair.public_key, media_type="text/plain")
    return PublicKeyResponse(
        public_key=keypair.public_key,
        comment=keypair.comment,
        generated_at=keypair.generated_at,
    )


@router.post(
    "/onboarding-sessions",
    response_model=OnboardingSessionCreateResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["onboarding-sessions"],
)
def create_onboarding_session(
    current: Annotated[UserResponse, Depends(require_authenticated_user)],
    ttl_minutes: int = Query(
        default=DEFAULT_SESSION_TTL_MINUTES,
        ge=1,
        le=120,
        description="Tempo de vida util da sessao de onboarding em minutos.",
    ),
) -> OnboardingSessionCreateResponse:
    try:
        service = OnboardingSessionService()
        session = service.create(user_id=current.id, ttl_minutes=ttl_minutes)
        return OnboardingSessionCreateResponse(
            session_id=str(session["session_id"]),
            expires_at=session["expires_at"],
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("onboarding_session.create.failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha ao criar sessao de onboarding.",
        ) from exc


@router.get(
    "/onboarding-sessions/{session_id}",
    response_model=OnboardingSessionStatusResponse,
    tags=["onboarding-sessions"],
)
def get_onboarding_session_status(
    current: Annotated[UserResponse, Depends(require_authenticated_user)],
    session_id: str,
) -> OnboardingSessionStatusResponse:
    try:
        service = OnboardingSessionService()
        session = service.get_status(session_id=session_id, user_id=current.id)
        return _to_status_response(session)
    except OnboardingSessionNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sessao de onboarding nao encontrada.",
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("onboarding_session.status.failed session_id=%s", session_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha ao consultar sessao de onboarding.",
        ) from exc


@router.post(
    "/onboarding-sessions/{session_id}/complete",
    response_model=OnboardingSessionStatusResponse,
    tags=["onboarding-sessions"],
)
def complete_onboarding_session(
    session_id: str,
    payload: OnboardingSessionCompleteRequest,
) -> OnboardingSessionStatusResponse:
    try:
        service = OnboardingSessionService()
        session = service.complete(
            session_id=session_id,
            session_token=payload.session_token,
            machine_uuid=payload.machine_uuid,
        )
        return _to_status_response(session)
    except OnboardingSessionNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sessao de onboarding nao encontrada.",
        )
    except OnboardingSessionTokenMismatchError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token da sessao de onboarding invalido.",
        )
    except OnboardingSessionExpiredError:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="Sessao de onboarding expirada.",
        )
    except OnboardingSessionAlreadyCompletedError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Sessao de onboarding ja foi concluida.",
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("onboarding_session.complete.failed session_id=%s", session_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha ao concluir sessao de onboarding.",
        ) from exc


@router.post(
    "/onboarding-sessions/{session_id}/attach-machine",
    response_model=OnboardingSessionStatusResponse,
    tags=["onboarding-sessions"],
)
def attach_existing_machine_to_session(
    session_id: str,
    payload: OnboardingSessionAttachMachineRequest,
    current: Annotated[UserResponse, Depends(require_authenticated_user)],
) -> OnboardingSessionStatusResponse:
    try:
        MachineService().get_by_uuid(payload.machine_uuid)
        session = OnboardingSessionService().attach_existing_machine(
            session_id=session_id,
            user_id=current.id,
            machine_uuid=payload.machine_uuid,
        )
        return _to_status_response(session)
    except MachineNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Maquina nao encontrada.")
    except OnboardingSessionNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sessao de onboarding nao encontrada.")
    except OnboardingSessionExpiredError:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="Sessao de onboarding expirada.")
    except OnboardingSessionAlreadyCompletedError:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Sessao de onboarding ja foi concluida.")


@router.get(
    "/scripts/synclab-setup.ps1",
    response_class=Response,
    tags=["bootstrap-download"],
)
def download_setup_script(
    current: Annotated[UserResponse, Depends(require_authenticated_user)],
    api_base_url: str | None = Query(
        default=None,
        description="URL base da API que será gravada como default no script.",
    ),
    session_id: str | None = Query(
        default=None,
        description="ID da sessao de onboarding associada a este download (opcional).",
    ),
) -> Response:
    service = OnboardingSessionService()
    path = BOOTSTRAP_SCRIPTS_DIR / "SyncLab-Setup.ps1"
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Script nao encontrado.")
    session_token: str | None = None
    if session_id:
        try:
            session = service.get_status(session_id=session_id, user_id=current.id)
        except OnboardingSessionNotFoundError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Sessao de onboarding nao encontrada.",
            )
        if str(session["status"]) not in {"pending", "used"}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Sessao de onboarding nao esta disponivel para download.",
            )
        session_token = str(session["session_token"])
    content = _read_text(path)
    content = _interpolate_script(
        content,
        api_base_url=api_base_url,
        session_id=session_id,
        session_token=session_token,
        agent_b64=_agent_script_base64(),
    )
    filename = "SyncLab-Setup.ps1"
    return Response(
        content=content,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename=\"{filename}\"",
        },
    )


@router.get(
    "/scripts/synclab-bootstrap.ps1",
    response_class=Response,
    tags=["bootstrap-download"],
    deprecated=True,
)
def download_bootstrap_script(
    current: Annotated[UserResponse, Depends(require_authenticated_user)],
    api_base_url: str | None = Query(
        default=None,
        description="URL base da API que sera gravada como default no script.",
    ),
) -> Response:
    """Alias legado. O SyncLab-Bootstrap.ps1 separado foi removido.

    Ele duplicava o setup e registrava a Scheduled Task com repeticao limitada a
    23h59, que era justamente a causa das maquinas pararem de reportar depois de
    um dia. Quem chamar esta URL recebe o instalador unificado e correto.
    """
    return download_setup_script(current=current, api_base_url=api_base_url, session_id=None)


@router.get(
    "/scripts/synclab-heartbeat.ps1",
    response_class=Response,
    tags=["bootstrap-download"],
    deprecated=True,
)
def download_heartbeat_script(
    _current: Annotated[UserResponse, Depends(require_authenticated_user)],
    api_base_url: str | None = Query(
        default=None,
        description="Mantido por compatibilidade; o agente resolve a URL pelo machine.json.",
    ),
) -> Response:
    """Alias legado: serve o SyncLab-Agent.ps1, que substituiu o heartbeat avulso.

    O agente nao e instalado sozinho -- quem o instala e o SyncLab-Setup.ps1.
    Este download serve para inspecao e diagnostico.
    """
    path = BOOTSTRAP_SCRIPTS_DIR / AGENT_SCRIPT_NAME
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Script nao encontrado.")
    return Response(
        content=_read_text(path),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{AGENT_SCRIPT_NAME}"',
        },
    )


@router.post(
    "/inventory/refresh",
    response_model=InventoryFile,
    status_code=status.HTTP_200_OK,
)
def refresh_inventory_now(
    _current: Annotated[UserResponse, Depends(require_authenticated_user)],
) -> InventoryFile:
    try:
        info = inventory_info()
        write_inventory()
        return InventoryFile(**info)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("inventory.refresh.failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha ao atualizar inventario.",
        ) from exc


@router.get(
    "/inventory",
    response_model=InventoryFile,
    status_code=status.HTTP_200_OK,
    tags=["inventory"],
)
def get_inventory_info(
    _current: Annotated[UserResponse, Depends(require_authenticated_user)],
) -> InventoryFile:
    try:
        info = inventory_info()
        return InventoryFile(**info)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("inventory.info.failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha ao ler inventario.",
        ) from exc
