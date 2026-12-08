from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.auth.router import require_authenticated_user
from app.eval_mode import is_eval_mode
from app.machines.service import MachineService
from app.schemas import (
    InventoryFile,
    MessageResponse,
    SyncStartRequest,
    SyncStartResponse,
    SyncStatusResponse,
    ToolSyncOutcomeResponse,
    UserResponse,
)
from app.inventory.generator import inventory_info
from app.sync.service import (
    SyncJobAlreadyRunningError,
    SyncJobNotFoundError,
    SyncMachineNotReadyError,
    SyncPlaybookEmptyError,
    SyncService,
    get_sync_service,
)

logger = logging.getLogger(__name__)

SyncServiceDependency = Annotated[SyncService, Depends(get_sync_service)]

router = APIRouter(
    prefix="/api/v1/sync",
    tags=["sync"],
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": MessageResponse},
        status.HTTP_401_UNAUTHORIZED: {"model": MessageResponse},
        status.HTTP_404_NOT_FOUND: {"model": MessageResponse},
        status.HTTP_409_CONFLICT: {"model": MessageResponse},
        status.HTTP_422_UNPROCESSABLE_ENTITY: {"model": MessageResponse},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": MessageResponse},
    },
)


def _to_start_response(job: dict) -> SyncStartResponse:
    return SyncStartResponse(
        sync_id=str(job["sync_uuid"]),
        status=str(job.get("status") or "running"),
    )


def _to_status_response(job: dict) -> SyncStatusResponse:
    raw_tool_results = job.get("tool_results")
    tool_results = None
    if isinstance(raw_tool_results, list):
        tool_results = []
        for item in raw_tool_results:
            if not isinstance(item, dict):
                continue
            try:
                tool_results.append(ToolSyncOutcomeResponse(**item))
            except Exception:
                logger.warning("sync.status.tool_result.invalid item=%r", item)
    return SyncStatusResponse(
        sync_id=str(job["sync_uuid"]),
        machine_uuid=str(job["machine_uuid"]),
        status=str(job.get("status") or "waiting"),
        progress=int(job.get("progress") or 0),
        current_step=(str(job["current_task"]) if job.get("current_task") else None),
        started_at=job.get("started_at"),
        finished_at=job.get("finished_at"),
        execution_time=(int(job["execution_time"]) if job.get("execution_time") is not None else None),
        logs=(str(job["logs"]) if job.get("logs") is not None else None),
        tool_results=tool_results,
        metrics=(job.get("metrics") or {}) if is_eval_mode() else None,
        created_at=job["created_at"],
    )


@router.post(
    "/start",
    response_model=SyncStartResponse,
    status_code=status.HTTP_201_CREATED,
)
def start_sync(
    payload: SyncStartRequest,
    user: Annotated[UserResponse, Depends(require_authenticated_user)],
    service: SyncServiceDependency,
) -> SyncStartResponse:
    try:
        job = service.start_sync(user.id, payload.machine_uuid)
    except SyncJobNotFoundError as exc:
        logger.warning("sync.start.not_found user=%s machine=%s", user.id, payload.machine_uuid)
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except SyncMachineNotReadyError as exc:
        logger.warning("sync.start.not_ready user=%s machine=%s", user.id, payload.machine_uuid)
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except SyncJobAlreadyRunningError as exc:
        logger.warning("sync.start.duplicate user=%s machine=%s", user.id, payload.machine_uuid)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except SyncPlaybookEmptyError as exc:
        logger.warning("sync.start.playbook_empty user=%s machine=%s", user.id, payload.machine_uuid)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("sync.start.failed user=%s machine=%s", user.id, payload.machine_uuid)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha ao iniciar a sincronizacao.",
        ) from exc
    logger.info(
        "sync.started sync=%s machine=%s user=%s",
        job.get("sync_uuid"),
        payload.machine_uuid,
        user.id,
    )
    return _to_start_response(job)


@router.get(
    "/{sync_id}",
    response_model=SyncStatusResponse,
    status_code=status.HTTP_200_OK,
)
def get_sync_status(
    sync_id: str,
    user: Annotated[UserResponse, Depends(require_authenticated_user)],
    service: SyncServiceDependency,
) -> SyncStatusResponse:
    try:
        job = service.get_job_status(sync_id)
    except SyncJobNotFoundError as exc:
        logger.warning("sync.status.not_found user=%s sync=%s", user.id, sync_id)
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("sync.status.failed user=%s sync=%s", user.id, sync_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha ao consultar status da sincronizacao.",
        ) from exc
    return _to_status_response(job)


@router.post(
    "/inventory/update",
    response_model=InventoryFile,
    status_code=status.HTTP_200_OK,
)
def update_inventory(
    user: Annotated[UserResponse, Depends(require_authenticated_user)],
) -> InventoryFile:
    try:
        info = inventory_info()
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("sync.inventory.update.failed user=%s", user.id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha ao atualizar inventario.",
        ) from exc
    logger.info(
        "sync.inventory.updated user=%s host_count=%s",
        user.id,
        info.get("host_count"),
    )
    return InventoryFile(
        path=str(info["path"]),
        host_count=int(info.get("host_count") or 0),
        generated_at=info["generated_at"],
    )
