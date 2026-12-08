from __future__ import annotations

import logging
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.auth.router import require_authenticated_user
from app.schemas import MessageResponse, UserResponse
from app.sync.service import SyncPlaybookEmptyError, SyncService, get_sync_service
from app.test_runs.schemas import (
    TestRunCreateRequest,
    TestRunDetail,
    TestRunSummary,
)
from app.test_runs.service import TestRunNotFoundError, TestRunService

logger = logging.getLogger(__name__)


def get_test_run_service(
    sync_service: Annotated[SyncService, Depends(get_sync_service)],
) -> TestRunService:
    return TestRunService(sync_service)


TestRunServiceDependency = Annotated[TestRunService, Depends(get_test_run_service)]
AuthUser = Annotated[UserResponse, Depends(require_authenticated_user)]

router = APIRouter(
    prefix="/api/v1/test-runs",
    tags=["test-runs"],
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": MessageResponse},
        status.HTTP_401_UNAUTHORIZED: {"model": MessageResponse},
        status.HTTP_404_NOT_FOUND: {"model": MessageResponse},
    },
)


@router.post("", response_model=TestRunDetail, status_code=status.HTTP_201_CREATED)
def create_test_run(
    payload: TestRunCreateRequest, user: AuthUser, service: TestRunServiceDependency
) -> TestRunDetail:
    try:
        run = service.create_run(user.id, payload.name, payload.notes, payload.machine_uuids)
    except SyncPlaybookEmptyError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return TestRunDetail(**service.get_run(str(run["id"])))


@router.get("", response_model=list[TestRunSummary])
def list_test_runs(_user: AuthUser, service: TestRunServiceDependency) -> list[TestRunSummary]:
    return [TestRunSummary(**r) for r in service.list_runs()]


@router.get("/export/{kind}.csv", response_class=Response)
def export_test_runs_csv(
    kind: Literal["execucoes", "ferramentas"],
    _user: AuthUser,
    service: TestRunServiceDependency,
    run_id: str | None = Query(default=None, description="Sem run_id: todas as rodadas."),
) -> Response:
    try:
        content = service.export_csv(kind, run_id)
    except TestRunNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    suffix = run_id or f"todas_{datetime.now().strftime('%Y%m%d_%H%M')}"
    return Response(
        content=content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{kind}_{suffix}.csv"'},
    )


@router.get("/{run_id}", response_model=TestRunDetail)
def get_test_run(run_id: str, _user: AuthUser, service: TestRunServiceDependency) -> TestRunDetail:
    try:
        return TestRunDetail(**service.get_run(run_id))
    except TestRunNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
