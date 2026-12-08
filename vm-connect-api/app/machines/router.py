from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.auth.router import require_authenticated_user
from app.machines.service import (
    MachineNotFoundError,
    MachineService,
    get_machine_service,
)
from app.schemas import (
    MachineHeartbeatRequest,
    MachineHeartbeatResponse,
    MachineRegisterRequest,
    MachineRegisterResponse,
    MachineStatusResponse,
    MachineResponse,
    MessageResponse,
    UserResponse,
)

logger = logging.getLogger(__name__)

MachineServiceDependency = Annotated[MachineService, Depends(get_machine_service)]

router = APIRouter(
    prefix="/api/v1/machines",
    tags=["machines"],
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": MessageResponse},
        status.HTTP_401_UNAUTHORIZED: {"model": MessageResponse},
        status.HTTP_404_NOT_FOUND: {"model": MessageResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": MessageResponse},
    },
)


@router.post(
    "/register",
    response_model=MachineRegisterResponse,
    status_code=status.HTTP_201_CREATED,
)
def register_machine(
    payload: MachineRegisterRequest,
    service: MachineServiceDependency,
) -> MachineRegisterResponse:
    try:
        result = service.register(payload)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("machine.register.failed ip=%s hostname=%s", payload.ip, payload.hostname)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha ao registrar a maquina.",
        ) from exc
    return result


@router.post(
    "/heartbeat",
    response_model=MachineHeartbeatResponse,
    status_code=status.HTTP_200_OK,
)
def machine_heartbeat(
    payload: MachineHeartbeatRequest,
    service: MachineServiceDependency,
) -> MachineHeartbeatResponse:
    try:
        return service.heartbeat(payload)
    except MachineNotFoundError as exc:
        logger.warning("machine.heartbeat.not_found uuid=%s", payload.machine_uuid)
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("machine.heartbeat.failed uuid=%s", payload.machine_uuid)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha ao processar heartbeat.",
        ) from exc


@router.get(
    "/{machine_uuid}/status",
    response_model=MachineStatusResponse,
    status_code=status.HTTP_200_OK,
)
def machine_status(
    machine_uuid: str,
    service: MachineServiceDependency,
) -> MachineStatusResponse:
    try:
        return service.get_status(machine_uuid)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("machine.status.failed uuid=%s", machine_uuid)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha ao consultar status.",
        ) from exc


@router.get(
    "/{machine_uuid}",
    response_model=MachineResponse,
    status_code=status.HTTP_200_OK,
)
def machine_detail(
    machine_uuid: str,
    service: MachineServiceDependency,
    _current: Annotated[UserResponse, Depends(require_authenticated_user)],
) -> MachineResponse:
    try:
        return service.get_by_uuid(machine_uuid)
    except MachineNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("machine.detail.failed uuid=%s", machine_uuid)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha ao consultar maquina.",
        ) from exc


@router.get(
    "",
    response_model=list[MachineResponse],
    status_code=status.HTTP_200_OK,
)
def list_machines(
    service: MachineServiceDependency,
    _current: Annotated[UserResponse, Depends(require_authenticated_user)],
) -> list[MachineResponse]:
    try:
        return service.list_machines()
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("machine.list.failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha ao listar maquinas.",
        ) from exc
