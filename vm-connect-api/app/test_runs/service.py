from __future__ import annotations

import logging
from typing import Any

from app.auth.security import parse_datetime
from app.machines.repository import MachineRepository
from app.playbook_tools.generator import PlaybookGenerationError
from app.sync.service import (
    SyncJobAlreadyRunningError,
    SyncJobNotFoundError,
    SyncMachineNotReadyError,
    SyncPlaybookEmptyError,
    SyncService,
)
from app.test_runs import csv_export
from app.test_runs.repository import TestRunRecord, TestRunRepository

logger = logging.getLogger(__name__)

_RUNNING_STATUSES = {"waiting", "running"}


class TestRunNotFoundError(Exception):
    __test__ = False


class TestRunService:
    __test__ = False

    def __init__(
        self,
        sync_service: SyncService,
        repository: TestRunRepository | None = None,
        machine_repository: MachineRepository | None = None,
    ) -> None:
        self.sync_service = sync_service
        self.repository = repository or TestRunRepository()
        self.machine_repository = machine_repository or MachineRepository()

    def _hostnames(self) -> dict[str, str]:
        return {
            str(m["machine_uuid"]): str(m.get("hostname") or "")
            for m in self.machine_repository.list_all()
        }

    def create_run(
        self, user_id: int, name: str, notes: str | None, machine_uuids: list[str]
    ) -> TestRunRecord:
        """Cria a rodada e dispara todas as máquinas ao mesmo tempo (cada
        sincronização já roda na sua própria thread). Máquina que não pode
        sincronizar não derruba a rodada: fica registrada como 'skipped'."""
        # O playbook é o mesmo para todas as máquinas: se for inválido, falha
        # uma vez só, antes de criar a rodada.
        try:
            tools = self.sync_service._playbook_repository.list_tools(
                int(user_id), enabled_only=True
            )
            self.sync_service._playbook_generator.render_yaml_only(tools)
        except PlaybookGenerationError as exc:
            raise SyncPlaybookEmptyError(str(exc)) from exc

        unique_uuids = list(dict.fromkeys(machine_uuids))
        run = self.repository.create(
            name=name, notes=notes, user_id=user_id, machine_count=len(unique_uuids)
        )
        hostnames = self._hostnames()
        skipped: list[dict[str, Any]] = []
        for machine_uuid in unique_uuids:
            try:
                self.sync_service.start_sync(
                    int(user_id), machine_uuid, test_run_id=str(run["id"])
                )
            except (
                SyncJobNotFoundError,
                SyncMachineNotReadyError,
                SyncJobAlreadyRunningError,
                SyncPlaybookEmptyError,
            ) as exc:
                skipped.append(
                    {
                        "machine_uuid": machine_uuid,
                        "hostname": hostnames.get(machine_uuid),
                        "reason": str(exc),
                    }
                )
        if skipped:
            self.repository.set_skipped(str(run["id"]), skipped)
            try:
                csv_export.append_skipped_to_disk(run, skipped)
            except Exception:
                logger.exception("test_run.csv_append_skipped.failed run=%s", run["id"])
        logger.info(
            "test_run.created run=%s machines=%d skipped=%d",
            run["id"],
            len(unique_uuids),
            len(skipped),
        )
        return self.repository.get(str(run["id"])) or run

    def _jobs(self, run_id: str) -> list[dict[str, Any]]:
        jobs = self.sync_service.repository.list_by_test_run(run_id)
        hostnames = self._hostnames()
        for job in jobs:
            snap = (job.get("metrics") or {}).get("machine_snapshot") or {}
            job["hostname"] = snap.get("hostname") or hostnames.get(str(job["machine_uuid"]))
        return jobs

    @staticmethod
    def _summary(run: dict[str, Any], jobs: list[dict[str, Any]]) -> dict[str, Any]:
        statuses = [str(j.get("status")) for j in jobs]
        starts = [parse_datetime(j.get("started_at")) for j in jobs]
        ends = [parse_datetime(j.get("finished_at")) for j in jobs]
        starts = [s for s in starts if s is not None]
        ends = [e for e in ends if e is not None]
        running = sum(1 for s in statuses if s in _RUNNING_STATUSES)
        started_at = min(starts) if starts else None
        finished_at = max(ends) if ends and running == 0 else None
        makespan = (
            int((finished_at - started_at).total_seconds())
            if started_at and finished_at
            else None
        )
        return {
            "id": run["id"],
            "name": run["name"],
            "notes": run.get("notes"),
            "created_at": run["created_at"],
            "machine_count": int(run.get("machine_count") or 0),
            "status": "running" if running else "finished",
            "running": running,
            "completed": statuses.count("completed"),
            "completed_with_errors": statuses.count("completed_with_errors"),
            "failed": statuses.count("failed"),
            "skipped": len(run.get("skipped") or []),
            "started_at": started_at,
            "finished_at": finished_at,
            "makespan_seconds": makespan,
        }

    @staticmethod
    def _job_view(job: dict[str, Any]) -> dict[str, Any]:
        metrics = job.get("metrics") or {}
        latency = metrics.get("tcp_latency") or {}
        tools = job.get("tool_results") or []
        count = lambda s: sum(1 for t in tools if t.get("status") == s)  # noqa: E731
        return {
            "sync_id": job["sync_uuid"],
            "machine_uuid": job["machine_uuid"],
            "hostname": job.get("hostname"),
            "status": job.get("status") or "waiting",
            "progress": int(job.get("progress") or 0),
            "current_step": job.get("current_task"),
            "started_at": job.get("started_at"),
            "finished_at": job.get("finished_at"),
            "execution_time": job.get("execution_time"),
            "tools_total": metrics.get("tools_enabled"),
            "installed": count("installed"),
            "already_installed": count("already_installed"),
            "failed": count("failed"),
            "unknown": count("unknown"),
            "latency_avg_ms": latency.get("avg_ms"),
            "latency_error": latency.get("error"),
            "ansible_ping_s": metrics.get("ansible_ping_s"),
            "tool_results": tools,
        }

    def list_runs(self) -> list[dict[str, Any]]:
        return [
            self._summary(run, self.sync_service.repository.list_by_test_run(str(run["id"])))
            for run in self.repository.list_all()
        ]

    def get_run(self, run_id: str) -> dict[str, Any]:
        run = self.repository.get(run_id)
        if run is None:
            raise TestRunNotFoundError("Rodada de teste nao encontrada.")
        jobs = self._jobs(run_id)
        detail = self._summary(run, jobs)
        detail["jobs"] = [self._job_view(j) for j in jobs]
        detail["skipped_machines"] = run.get("skipped") or []
        return detail

    def export_csv(self, kind: str, run_id: str | None = None) -> str:
        if run_id:
            run = self.repository.get(run_id)
            if run is None:
                raise TestRunNotFoundError("Rodada de teste nao encontrada.")
            runs = [run]
        else:
            runs = list(reversed(self.repository.list_all()))  # mais antiga primeiro
        rows: list[dict[str, str]] = []
        for run in runs:
            jobs = self._jobs(str(run["id"]))
            if kind == "ferramentas":
                for job in jobs:
                    rows.extend(csv_export.tool_rows(run, job))
            else:
                rows.extend(csv_export.execution_row(run, job) for job in jobs)
                rows.extend(csv_export.skipped_row(run, s) for s in run.get("skipped") or [])
        columns = csv_export.TOOL_COLUMNS if kind == "ferramentas" else csv_export.EXECUTION_COLUMNS
        return csv_export.to_csv_text(columns, rows)
