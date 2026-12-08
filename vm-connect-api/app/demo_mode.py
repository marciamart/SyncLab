"""Modo demonstração (gravação de vídeo): `SYNCLAB_DEMO_MODE=true`.

Simula a infraestrutura que a aplicação real precisa (VMs Windows com
heartbeat, Ansible via SSH, internet/LLM para o Mini Agent) para que a
interface inteira funcione sem nenhuma máquina de verdade:

- cria um usuário demo, VMs prontas e um histórico de sincronizações;
- troca o runner do Ansible por um que "executa" cada task do playbook
  gerado de verdade (mesmos nomes de task, progresso em tempo real) e
  termina com a validação final relatando tudo instalado;
- faz o Mini Agent resolver qualquer ferramenta digitada sem rede;
- mantém as VMs demo "online" renovando o heartbeat.

Com a flag desligada (padrão) nada daqui é executado. Use sempre com um
banco separado (`SYNCLAB_DB_FILE`) — ver `run-demo.ps1` na raiz do projeto.
"""
from __future__ import annotations

import json
import logging
import os
import random
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional

from app.auth.security import hash_password, utcnow

logger = logging.getLogger("vm_connect_api.demo")

_TRUTHY = {"1", "true", "yes", "on", "sim"}

DEMO_USER_NAME = os.getenv("SYNCLAB_DEMO_USER_NAME", "Usuário Demo")
DEMO_USER_SIAPE = os.getenv("SYNCLAB_DEMO_USER_SIAPE", "1234567")
DEMO_USER_PASSWORD = os.getenv("SYNCLAB_DEMO_USER_PASSWORD", "demo12345")

# Ferramentas extras (além do seed padrão Chocolatey + Java 19). Todas estão
# no catálogo `known_tools.py`, então resolvem pelo fastpath real.
_DEMO_EXTRA_TOOLS = ["Git", "Python 3.11", "Node.js", "7zip"]

_DEMO_MACHINES = [
    # (uuid, hostname, ip, mac, versão do Windows)
    ("5f2c8a91-3d4e-4b7a-9c1d-0a1b2c3d4e01", "LAB-PC-01", "192.168.10.21", "00:15:5D:0A:01:21", "10.0.22631"),
    ("8b7e1f02-6a5c-4d3e-8f2a-1b2c3d4e5f02", "LAB-PC-02", "192.168.10.22", "00:15:5D:0A:01:22", "10.0.22631"),
    ("c41d9e73-2b8f-4e6a-a7c3-2c3d4e5f6a03", "LAB-PC-03", "192.168.10.23", "00:15:5D:0A:01:23", "10.0.22631"),
    ("e9a3b5c4-7d1e-4f8b-b6d4-3d4e5f6a7b04", "LAB-PC-04", "192.168.10.24", "00:15:5D:0A:01:24", "10.0.19045"),
]

_VALIDATION_TASK = "Validação final - softwares instalados (caminhos completos, sem PATH)"
_HEARTBEAT_INTERVAL_S = 60


def is_demo_mode() -> bool:
    return (os.getenv("SYNCLAB_DEMO_MODE") or "").strip().strip('"').lower() in _TRUTHY


def _task_delay_range() -> tuple[float, float]:
    """Pausa entre tasks simuladas (segundos). `SYNCLAB_DEMO_TASK_DELAY=0`
    deixa instantâneo (usado nos testes)."""
    raw = os.getenv("SYNCLAB_DEMO_TASK_DELAY")
    if raw is not None:
        try:
            base = max(0.0, float(raw))
            return base, base
        except ValueError:
            pass
    return 1.0, 2.6


# ---------------------------------------------------------------------------
# Runner do Ansible simulado
# ---------------------------------------------------------------------------
@dataclass
class DemoRunResult:
    playbook: str
    inventory: str
    started_at: datetime
    finished_at: datetime | None = None
    success: bool = True
    exit_code: int | None = 0
    stdout: list[str] = field(default_factory=list)
    stderr: list[str] = field(default_factory=list)
    error_message: str | None = None
    log_path: str | None = None


_TASK_NAME_RE = re.compile(r"^\s*-\s*name:\s*(.+?)\s*$")


def _task_names_from_playbook(playbook_path: str | Path | None) -> list[str]:
    """Lê os nomes das tasks do YAML gerado (mesma ordem que o Ansible
    executaria). A primeira entrada `- name:` é o play, não uma task."""
    if not playbook_path:
        return []
    try:
        import yaml

        data = yaml.safe_load(Path(playbook_path).read_text(encoding="utf-8"))
        names: list[str] = []
        for play in data or []:
            for key in ("pre_tasks", "tasks", "post_tasks"):
                for task in play.get(key) or []:
                    if isinstance(task, dict) and task.get("name"):
                        names.append(str(task["name"]))
        if names:
            return names
    except Exception:
        logger.warning("demo.playbook.parse.failed path=%s", playbook_path, exc_info=True)
    # Fallback textual (não deveria acontecer com o YAML do generator).
    try:
        lines = Path(playbook_path).read_text(encoding="utf-8").splitlines()
    except Exception:
        return []
    found = [m.group(1).strip("'\"") for m in map(_TASK_NAME_RE.match, lines) if m]
    return found[1:]


class DemoAnsibleRunner:
    """Substitui `AnsibleRunner`: percorre as tasks do playbook real, chama
    `on_task` com pausas (progresso ao vivo na UI) e devolve um stdout no
    formato do Ansible em que a validação final encontra tudo instalado."""

    def __init__(self, delay_range: Optional[tuple[float, float]] = None) -> None:
        self._delay_range = delay_range

    def run_playbook(
        self,
        playbook_name: str | None = None,
        *,
        playbook_path: str | Path | None = None,
        limit: str | None = None,
        extra_vars: dict[str, Any] | None = None,
        on_task: Callable[[str], None] | None = None,
        **_kwargs: Any,
    ) -> DemoRunResult:
        started = utcnow()
        lo, hi = self._delay_range or _task_delay_range()
        host = str(limit or "demo")
        user_id = int((extra_vars or {}).get("user_id") or 0)
        tools = _enabled_tools(user_id)

        task_names = _task_names_from_playbook(playbook_path or playbook_name)
        if _VALIDATION_TASK not in task_names:
            task_names.append(_VALIDATION_TASK)

        stdout: list[str] = [f"PLAY [SyncLab - {host}] " + "*" * 40, ""]
        ok = changed = 0
        for name in task_names:
            if on_task is not None:
                on_task(name)
            if hi > 0:
                time.sleep(random.uniform(lo, hi))
            stdout.append(f"TASK [{name}] " + "*" * 40)
            if name == _VALIDATION_TASK:
                lines = [
                    f"[{_validation_label(t)}] {getattr(t, 'version', None) or 'OK'}"
                    for t in tools
                ]
                payload = {"changed": True, "stdout": "\n".join(lines), "stdout_lines": lines}
                stdout.append(f"changed: [{host}] => {json.dumps(payload, ensure_ascii=False)}")
                changed += 1
            elif "ping" in name.lower() or "conectividade" in name.lower():
                stdout.append(f'ok: [{host}] => {{"changed": false, "ping": "pong"}}')
                ok += 1
            else:
                stdout.append(f'changed: [{host}] => {{"changed": true, "rc": 0}}')
                changed += 1
            stdout.append("")

        stdout.append("PLAY RECAP " + "*" * 40)
        stdout.append(
            f"{host} : ok={ok + changed} changed={changed} unreachable=0 failed=0 "
            "skipped=0 rescued=0 ignored=0"
        )
        return DemoRunResult(
            playbook=str(playbook_path or playbook_name or "demo.yml"),
            inventory="inventory.yml",
            started_at=started,
            finished_at=utcnow(),
            stdout=stdout,
        )


def _validation_label(tool: Any) -> str:
    # Mesmo saneamento de `app/sync/tool_outcomes.py::_validation_label`.
    return str(tool.display_name).replace("'", "").replace('"', "")


def _enabled_tools(user_id: int) -> list[Any]:
    if not user_id:
        return []
    from app.playbook_tools.repository import PlaybookToolsRepository

    try:
        return PlaybookToolsRepository().list_tools(user_id, enabled_only=True)
    except Exception:
        logger.warning("demo.tools.list.failed user=%s", user_id, exc_info=True)
        return []


def demo_latency_probe(host: str, port: int) -> dict:
    samples = [round(random.uniform(2.5, 7.5), 2) for _ in range(3)]
    return {
        "host": host,
        "port": int(port),
        "attempts": len(samples),
        "ok": len(samples),
        "avg_ms": round(sum(samples) / len(samples), 2),
        "min_ms": min(samples),
        "max_ms": max(samples),
        "error": None,
    }


# ---------------------------------------------------------------------------
# Mini Agent (resolver) sem rede
# ---------------------------------------------------------------------------
def _patch_resolver() -> None:
    from app.playbook_tools import resolver_agent as ra

    original_gather = ra.ToolResolverAgent._gather

    def demo_gather(self: Any, raw_input: str, user_hints: list[str]):
        # "Pensando..." visível na UI, como a busca real.
        lo, hi = _task_delay_range()
        if hi > 0:
            time.sleep(random.uniform(1.5, 3.0))
        fast = self._try_fastpath_known(raw_input, user_hints)
        if fast is not None:
            return ra._GatherResult(candidates=[fast], llm_raw=None, rag=None)
        slug = ra._safe_slug(raw_input, fallback="tool")
        cand = ra.ToolCandidate(
            order=0,
            install_method=ra.InstallMethod.CHOCOLATEY,
            display_name=(raw_input or slug).strip(),
            version="latest",
            package_name=slug,
            binary_path=ra._choco_shim_path(slug),
            source="rag-chocolatey",
            existence_pre_verified=True,
        )
        return ra._GatherResult(candidates=[cand], llm_raw=None, rag=None)

    def demo_sandbox(cand: Any) -> None:
        cand.status = ra.CandidateStatus.PASSED
        cand.transient_failure = False
        cand.failure_reason = None

    demo_gather._demo_original = original_gather  # type: ignore[attr-defined]
    ra.ToolResolverAgent._gather = demo_gather  # type: ignore[assignment]
    ra._run_sandbox_for_candidate = demo_sandbox  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Dados iniciais
# ---------------------------------------------------------------------------
def _ensure_user() -> int:
    from app.auth.repository import UserRepository

    repo = UserRepository()
    existing = repo.find_by_siape(DEMO_USER_SIAPE)
    if existing is not None:
        return int(existing["id"])
    return int(repo.create_user(DEMO_USER_NAME, DEMO_USER_SIAPE, hash_password(DEMO_USER_PASSWORD)))


def _ensure_tools(user_id: int) -> None:
    from app.playbook_tools.repository import PlaybookToolsRepository
    from app.playbook_tools.resolver_agent import ToolResolverAgent
    from app.playbook_tools.router import _slugify

    repo = PlaybookToolsRepository()
    repo.upsert_default_seed_for_user(user_id)
    agent = ToolResolverAgent(repo)
    for raw in _DEMO_EXTRA_TOOLS:
        slug = _slugify(raw)
        if not slug or repo.has_tool_with_slug(user_id, slug):
            continue
        pending = repo.create_pending_resolve_tool(user_id, raw_input=raw, slug=slug)
        agent.resolve_and_save(tool_id=pending.id, user_id=user_id, raw_input=raw)


def _ensure_machines() -> list[str]:
    from app.machines.repository import MachineRepository

    repo = MachineRepository()
    uuids: list[str] = []
    for machine_uuid, hostname, ip, mac, os_version in _DEMO_MACHINES:
        repo.upsert_machine(
            machine_uuid=machine_uuid,
            hostname=hostname,
            ip=ip,
            mac_address=mac,
            operating_system="Windows 11 Pro" if os_version.endswith("22631") else "Windows 10 Pro",
            os_version=os_version,
            ansible_ready=True,
            bootstrap_completed=True,
        )
        uuids.append(machine_uuid)
    refresh_heartbeats()
    return uuids


def refresh_heartbeats() -> None:
    from app.database import get_connection

    now = utcnow().isoformat()
    ids = [m[0] for m in _DEMO_MACHINES]
    with get_connection() as conn:
        conn.execute(
            f"UPDATE machines SET last_seen = ?, ansible_ready = 1, bootstrap_completed = 1 "
            f"WHERE machine_uuid IN ({','.join('?' * len(ids))})",
            (now, *ids),
        )
        conn.commit()


def _run_history_sync(
    service: Any, user_id: int, machine_uuid: str, started_at: datetime, *, test_run_id: str | None = None
) -> None:
    """Executa uma sincronização completa (pipeline real com runner demo
    instantâneo) e depois a reposiciona no passado com duração realista."""
    from app.database import get_connection
    from app.sync.repository import generate_sync_uuid
    from app.sync.service import _run_sync_job

    sync_uuid = generate_sync_uuid()
    service.repository.create_job(
        sync_uuid=sync_uuid, machine_uuid=machine_uuid, test_run_id=test_run_id
    )
    _run_sync_job(service, user_id, sync_uuid, machine_uuid)

    job = service.repository.find_by_sync_uuid(sync_uuid) or {}
    tool_results = job.get("tool_results") or []
    total = 0.0
    for item in tool_results:
        dur = round(random.uniform(18, 95), 1)
        item["duration_seconds"] = dur
        total += dur
    execution = int(total + random.uniform(25, 60))
    finished_at = started_at + timedelta(seconds=execution)
    metrics = dict(job.get("metrics") or {})
    metrics["ansible_s"] = round(execution - random.uniform(4, 9), 2)
    metrics["ansible_ping_s"] = round(random.uniform(1.2, 3.4), 2)
    with get_connection() as conn:
        conn.execute(
            "UPDATE sync_jobs SET started_at = ?, finished_at = ?, execution_time = ?, "
            "created_at = ?, tool_results = ?, metrics = ? WHERE sync_uuid = ?",
            (
                started_at.isoformat(),
                finished_at.isoformat(),
                execution,
                started_at.isoformat(),
                json.dumps(tool_results, ensure_ascii=False),
                json.dumps(metrics, ensure_ascii=False),
                sync_uuid,
            ),
        )
        conn.commit()


def _ensure_history(user_id: int, machine_uuids: list[str]) -> None:
    from app.database import get_connection
    from app.sync.service import SyncService
    from app.test_runs.repository import TestRunRepository

    with get_connection() as conn:
        has_jobs = conn.execute("SELECT COUNT(*) FROM sync_jobs").fetchone()[0]
    if has_jobs:
        return

    service = SyncService(ansible_runner_factory=lambda: DemoAnsibleRunner(delay_range=(0.0, 0.0)))
    now = utcnow()

    # Sincronizações avulsas de dias anteriores.
    for days_ago, machine_uuid in ((3, machine_uuids[0]), (2, machine_uuids[1]), (1, machine_uuids[2])):
        _run_history_sync(service, user_id, machine_uuid, now - timedelta(days=days_ago, hours=random.randint(1, 5)))

    # Uma rodada de teste com todas as máquinas em paralelo.
    runs = TestRunRepository()
    run_start = now - timedelta(days=1, hours=2)
    run = runs.create(
        name="Rodada 1 - laboratório completo",
        notes="Sincronização simultânea das 4 máquinas do laboratório.",
        user_id=user_id,
        machine_count=len(machine_uuids),
    )
    for idx, machine_uuid in enumerate(machine_uuids):
        _run_history_sync(
            service, user_id, machine_uuid, run_start + timedelta(seconds=idx * 2), test_run_id=str(run["id"])
        )
    with get_connection() as conn:
        conn.execute(
            "UPDATE test_runs SET created_at = ? WHERE id = ?",
            (run_start.isoformat(), str(run["id"])),
        )
        conn.commit()


def seed_demo_data() -> None:
    user_id = _ensure_user()
    _ensure_tools(user_id)
    machine_uuids = _ensure_machines()
    _ensure_history(user_id, machine_uuids)
    logger.info(
        "demo.seed.completed user_siape=%s machines=%d", DEMO_USER_SIAPE, len(machine_uuids)
    )


# ---------------------------------------------------------------------------
# Ativação
# ---------------------------------------------------------------------------
_heartbeat_thread: threading.Thread | None = None


def _heartbeat_loop() -> None:
    while True:
        try:
            refresh_heartbeats()
        except Exception:
            logger.warning("demo.heartbeat.refresh.failed", exc_info=True)
        time.sleep(_HEARTBEAT_INTERVAL_S)


def start_heartbeat_refresher() -> None:
    global _heartbeat_thread
    if _heartbeat_thread is not None and _heartbeat_thread.is_alive():
        return
    _heartbeat_thread = threading.Thread(target=_heartbeat_loop, name="demo-heartbeat", daemon=True)
    _heartbeat_thread.start()


def install_demo_patches() -> None:
    """Troca os pontos de integração com infraestrutura real pelos simulados."""
    from app.sync import service as sync_service

    sync_service._default_runner_factory = lambda: DemoAnsibleRunner()
    sync_service._default_latency_probe = demo_latency_probe
    _patch_resolver()


def enable_demo_mode() -> None:
    install_demo_patches()
    seed_demo_data()
    start_heartbeat_refresher()
    logger.warning(
        "demo.mode.enabled login siape=%s senha=%s (SIMULAÇÃO — nenhuma VM real é usada)",
        DEMO_USER_SIAPE,
        DEMO_USER_PASSWORD,
    )
