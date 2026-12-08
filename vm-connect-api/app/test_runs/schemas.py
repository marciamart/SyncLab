from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas import ToolSyncOutcomeResponse


class TestRunCreateRequest(BaseModel):
    __test__ = False

    name: str = Field(min_length=1, max_length=120)
    notes: str | None = Field(default=None, max_length=2000)
    machine_uuids: list[str] = Field(min_length=1, max_length=500)

    model_config = ConfigDict(str_strip_whitespace=True)


class TestRunSkipped(BaseModel):
    __test__ = False

    machine_uuid: str
    hostname: str | None = None
    reason: str


class TestRunJob(BaseModel):
    __test__ = False

    sync_id: str
    machine_uuid: str
    hostname: str | None = None
    status: str
    progress: int
    current_step: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    execution_time: int | None = None
    tools_total: int | None = None
    installed: int = 0
    already_installed: int = 0
    failed: int = 0
    unknown: int = 0
    latency_avg_ms: float | None = None
    latency_error: str | None = None
    ansible_ping_s: float | None = None
    tool_results: list[ToolSyncOutcomeResponse] = []


class TestRunSummary(BaseModel):
    __test__ = False

    id: str
    name: str
    notes: str | None = None
    created_at: datetime
    machine_count: int
    status: str  # "running" | "finished"
    running: int = 0
    completed: int = 0
    completed_with_errors: int = 0
    failed: int = 0
    skipped: int = 0
    started_at: datetime | None = None
    finished_at: datetime | None = None
    makespan_seconds: int | None = None


class TestRunDetail(TestRunSummary):
    jobs: list[TestRunJob] = []
    skipped_machines: list[TestRunSkipped] = []
