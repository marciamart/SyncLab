from __future__ import annotations

import logging
import threading
import time
from typing import Annotated, Any, Callable

from fastapi import Depends

from app.auth.security import parse_datetime, utcnow
from app.eval_mode import is_eval_mode
from app.inventory.generator import DEFAULT_ANSIBLE_PORT, write_inventory
from app.machines.repository import MachineRepository
from app.machines.service import (
    MachineNotFoundError,
    MachineService,
    get_machine_service,
    heartbeat_offline_minutes,
)
from app.playbook_tools.generator import (
    DynamicPlaybookGenerator,
    PlaybookGenerationError,
    get_dynamic_playbook_generator,
)
from app.playbook_tools.repository import (
    PlaybookToolsRepository,
    get_playbook_repo,
)
from app.sync.repository import (
    SyncJobRecord,
    SyncJobRepository,
    generate_sync_uuid,
)
from app.sync.metrics import (
    compute_ansible_ping_seconds,
    compute_tool_durations,
    measure_tcp_latency,
)
from app.sync.tool_outcomes import parse_tool_outcomes

logger = logging.getLogger(__name__)


class SyncJobNotFoundError(Exception):
    pass


class SyncJobAlreadyRunningError(Exception):
    pass


class SyncMachineNotReadyError(Exception):
    pass


class SyncPlaybookEmptyError(Exception):
    pass


def _machine_online_threshold_minutes() -> int:
    # Fonte unica: mesma configuracao usada para o status exibido no painel.
    return heartbeat_offline_minutes()


def _is_machine_ready(machine_record: dict[str, Any]) -> tuple[bool, str]:
    if not machine_record:
        return False, "Maquina nao encontrada."
    if not bool(machine_record.get("bootstrap_completed")):
        return False, "Bootstrap nao concluido para esta maquina."
    if not bool(machine_record.get("ansible_ready")):
        return False, "SSH e chave publica ainda nao foram preparados."
    last_seen = parse_datetime(machine_record.get("last_seen"))
    if last_seen is None:
        return False, "Maquina ainda nao enviou heartbeat."
    diff_seconds = (utcnow() - last_seen).total_seconds()
    if diff_seconds > _machine_online_threshold_minutes() * 60:
        return False, f"Maquina offline ultimo heartbeat ha {int(diff_seconds)}s."
    return True, ""


def get_sync_job_repository() -> SyncJobRepository:
    return SyncJobRepository()


def get_sync_service(
    repository: Annotated[SyncJobRepository, Depends(get_sync_job_repository)],
    machine_service: Annotated[MachineService, Depends(get_machine_service)],
    playbook_repository: Annotated[
        PlaybookToolsRepository, Depends(get_playbook_repo)
    ],
    playbook_generator: Annotated[
        DynamicPlaybookGenerator, Depends(get_dynamic_playbook_generator)
    ],
) -> SyncService:
    return SyncService(
        repository=repository,
        machine_service=machine_service,
        inventory_refresh=write_inventory,
        ansible_runner_factory=_default_runner_factory,
        playbook_repository=playbook_repository,
        playbook_generator=playbook_generator,
    )


class SyncService:
    def __init__(
        self,
        repository: SyncJobRepository | None = None,
        machine_service: MachineService | None = None,
        inventory_refresh: Callable[[], Any] | None = None,
        ansible_runner_factory: Callable[[], Any] | None = None,
        playbook_repository: PlaybookToolsRepository | None = None,
        playbook_generator: DynamicPlaybookGenerator | None = None,
    ) -> None:
        self.repository = repository or SyncJobRepository()
        self.machine_service = machine_service or MachineService(
            repository=MachineRepository(),
        )
        self._inventory_refresh = inventory_refresh or write_inventory
        self._ansible_runner_factory = ansible_runner_factory or _default_runner_factory
        self._playbook_repository = playbook_repository or get_playbook_repo()
        self._playbook_generator = playbook_generator or get_dynamic_playbook_generator()

    def start_sync(
        self, user_id: int, machine_uuid: str, *, test_run_id: str | None = None
    ) -> SyncJobRecord:
        try:
            machine = self.machine_service.get_by_uuid(machine_uuid)
        except MachineNotFoundError as exc:
            raise SyncJobNotFoundError("Maquina nao encontrada.") from exc
        ready, reason = _is_machine_ready(dict(machine))
        if not ready:
            raise SyncMachineNotReadyError(reason)
        existing = self.repository.find_running_by_machine(machine_uuid)
        if existing is not None:
            raise SyncJobAlreadyRunningError(
                f"Ja existe sincronizacao em andamento para esta maquina: {existing.get('sync_uuid')}"
            )
        # Prevalidate playbook (antes de criar o job) — falha cedo para o usuário saber
        try:
            enabled = self._playbook_repository.list_tools(int(user_id), enabled_only=True)
            self._playbook_generator.render_yaml_only(enabled)
        except PlaybookGenerationError as exc:
            raise SyncPlaybookEmptyError(str(exc)) from exc
        sync_uuid = generate_sync_uuid()
        job = self.repository.create_job(
            sync_uuid=sync_uuid, machine_uuid=machine_uuid, test_run_id=test_run_id
        )
        thread = threading.Thread(
            target=_execute_sync_in_background,
            args=(self, int(user_id), sync_uuid, machine_uuid),
            daemon=True,
        )
        thread.start()
        return job

    def get_job_status(self, sync_uuid: str) -> SyncJobRecord:
        job = self.repository.find_by_sync_uuid(sync_uuid)
        if job is None:
            raise SyncJobNotFoundError("Sincronizacao nao encontrada.")
        return job


def _default_latency_probe(host: str, port: int) -> dict:
    """Ponto de troca para testes (como `_default_runner_factory`)."""
    return measure_tcp_latency(host, port)


def _default_runner_factory() -> Any:
    from app.ansible.runner import AnsibleRunner

    return AnsibleRunner()


def _sanitize_host_alias(hostname: str) -> str:
    allowed = []
    for ch in hostname:
        if ch.isalnum() or ch in "-_":
            allowed.append(ch)
        else:
            allowed.append("_")
    sanitized = "".join(allowed).strip("_") or "host"
    if sanitized and sanitized[0].isdigit():
        sanitized = f"host_{sanitized}"
    return sanitized


def _summary_from_result(result: Any) -> str:
    import re

    lines: list[str] = []
    if getattr(result, "started_at", None):
        lines.append(f"started_at={result.started_at.isoformat()}")
    if getattr(result, "finished_at", None):
        lines.append(f"finished_at={result.finished_at.isoformat()}")
    if getattr(result, "success", None) is not None:
        lines.append(f"success={result.success}")
    if getattr(result, "exit_code", None) is not None:
        lines.append(f"exit_code={result.exit_code}")
    if getattr(result, "error_message", None):
        lines.append(f"error={result.error_message}")

    all_std = (
        "\n".join(getattr(result, "stdout", []) or [])
        + "\n"
        + "\n".join(getattr(result, "stderr", []) or [])
    )
    has_play_recap = bool(re.search(r"^PLAY RECAP\s*\*+", all_std, re.I | re.M))

    failed_tasks: list[str] = []
    failed_msg_lines: list[str] = []
    for m in re.finditer(r"^fatal:\s*\[([^\]]+)\]:\s*FAILED!\s*=>\s*(\{.*\})\s*$", all_std, re.I | re.M):
        host, blob = m.group(1), m.group(2)
        try:
            import json
            data = json.loads(blob)
            tname = data.get("msg") or data.get("reason") or str(blob)
            if isinstance(tname, str) and len(tname) > 240:
                tname = tname[:240] + "..."
            failed_tasks.append(f"{host}: {tname}")
        except Exception:
            failed_tasks.append(f"{host}: {blob[:120]}")

    for idx, line in enumerate(all_std.splitlines()):
        if "fatal:" in line and "FAILED!" in line:
            failed_msg_lines.append(line.strip())
            break
    fatal_idx = None
    for idx, line in enumerate(all_std.splitlines()):
        if line.strip().startswith("TASK ["):
            pass
    for m in re.finditer(r"^\s*TASK\s*\[([^\]]+)\]\s*\*+", all_std, re.I | re.M):
        task_name = m.group(1).strip()
        if "fatal:" not in all_std:
            continue
    if "FAILED!" in all_std:
        last_fatal = None
        for ln in all_std.splitlines():
            if ln.strip().startswith("TASK ["):
                last_task = ln.strip()
            if "fatal:" in ln and "FAILED!" in ln:
                if last_task and last_task not in failed_msg_lines:
                    failed_msg_lines.insert(0, last_task)
                break

    if has_play_recap and (getattr(result, "exit_code", None) in (2, 1) or failed_tasks or "FAILED!" in all_std):
        lines.append(
            "diagnostico=Ansible executou ate' o PLAY RECAP mas falhou em tarefas."
            " Inventario e conectividade (ping) estavam OK."
        )
        if failed_msg_lines:
            lines.append("tarefa_falhou=" + (" | ".join(failed_msg_lines)))
        if failed_tasks:
            lines.append("erro_tarefa=" + (" ; ".join(failed_tasks[:3])))

    if (
        getattr(result, "exit_code", None) == 4
        and getattr(result, "error_message") is None
    ):
        empty_inv_pattern = (
            r"provided hosts list is empty"
            r"|No inventory was parsed"
            r"|inventory source not existing"
            r"|no hosts matched"
            r"|0 hosts matched"
            r"|Skipping.*no.*hosts? matched"
            r"|no hosts available"
            r"|None of the provided hosts matched"
            r"|not matched any host"
        )
        if re.search(empty_inv_pattern, all_std, re.I | re.M) and not has_play_recap:
            lines.append(
                "diagnostico=Ansible nao encontrou hosts no inventario para o --limit"
                " informado. Confira se a maquina foi cadastrada (heartbeat OK),"
                " clique em 'Atualizar inventario' antes de sincronizar,"
                " e verifique se o hostname/machine_uuid bate exatamente com a"
                " chave de host no arquivo inventory.yml do Ansible."
            )
        elif has_play_recap:
            lines.append(
                "diagnostico=Ansible executou o playbook (PLAY RECAP existe),"
                " mas a conexao SSH/WinRM ou uma tarefa falhou."
                " Nao e' problema de inventario vazio / --limit invalido."
                " Verifique STDOUT/STDERR para erros de 'Connection timed out',"
                " 'Permission denied', 'Host key verification failed' ou UNREACHABLE."
            )
        elif "No config file found" in all_std or "using defaults" in all_std:
            lines.append(
                "diagnostico=Ansible retornou exit_code=4 (0 hosts)."
                " Provavelmente nao existem hosts no inventario que batam com a maquina"
                " selecionada. Execute 'Atualizar inventario' e se continuar execute o"
                " onboarding da VM novamente apos limpar a pasta"
                " C:\\ProgramData\\SyncLab na VM."
            )
    lines.append("")
    lines.append("=== STDOUT ===")
    lines.extend(getattr(result, "stdout", []) or [])
    lines.append("")
    lines.append("=== STDERR ===")
    lines.extend(getattr(result, "stderr", []) or [])
    return "\n".join(lines)


def _execute_sync_in_background(
    service: SyncService,
    user_id: int,
    sync_uuid: str,
    machine_uuid: str,
) -> None:
    try:
        _run_sync_job(service, user_id, sync_uuid, machine_uuid)
    finally:
        # Sincronizações de uma rodada de teste também vão para o CSV em disco
        # (seja qual for o desfecho: concluída, com pendências ou falha).
        try:
            from app.test_runs.csv_export import append_job_to_disk

            job = service.repository.find_by_sync_uuid(sync_uuid)
            if job is not None and job.get("test_run_id"):
                append_job_to_disk(job)
        except Exception:
            logger.exception("sync.metrics.csv_append.failed sync=%s", sync_uuid)


def _run_sync_job(
    service: SyncService,
    user_id: int,
    sync_uuid: str,
    machine_uuid: str,
) -> None:
    repository = service.repository
    started_record = repository.mark_running(sync_uuid)
    started_at_iso = (started_record or {}).get("started_at")
    try:
        repository.update_progress(
            sync_uuid,
            progress=10,
            current_task="Atualizando inventario do Ansible",
            append_logs="[sync] Inventario sendo reconstruido a partir do SQLite.\n",
        )
        try:
            service._inventory_refresh()
        except Exception as exc:
            logger.exception("sync.inventory.refresh.failed sync=%s", sync_uuid)
            repository.mark_failed(
                sync_uuid,
                error_message=f"Falha ao atualizar inventario: {exc}",
                started_at_iso=started_at_iso,
            )
            return

        repository.update_progress(
            sync_uuid,
            progress=15,
            current_task="Verificando conexao com a maquina",
            append_logs="[sync] Inventario atualizado.\n",
        )
        try:
            machine = service.machine_service.get_by_uuid(machine_uuid)
        except MachineNotFoundError as exc:
            repository.mark_failed(
                sync_uuid,
                error_message="Maquina nao encontrada durante a execucao.",
                started_at_iso=started_at_iso,
            )
            raise SyncJobNotFoundError("Maquina nao encontrada.") from exc

        # Retrato da máquina no momento do teste: o cadastro pode mudar depois
        # (IP, versão do Windows), mas o CSV precisa refletir a execução.
        latency = _default_latency_probe(machine.ip, DEFAULT_ANSIBLE_PORT)
        repository.set_metrics(
            sync_uuid,
            {
                "machine_snapshot": {
                    "hostname": machine.hostname,
                    "ip": machine.ip,
                    "mac": machine.mac_address,
                    "os": machine.operating_system,
                    "os_version": machine.os_version,
                },
                "tcp_latency": latency,
            },
        )
        latency_txt = (
            f"{latency['avg_ms']} ms"
            if latency.get("avg_ms") is not None
            else f"sem resposta ({latency.get('error')})"
        )
        repository.update_progress(
            sync_uuid,
            progress=22,
            current_task="Preparando ambiente do Ansible",
            append_logs=(
                f"[sync] Alvo: {machine.hostname} ({machine.ip}).\n"
                f"[sync] Latencia TCP porta {DEFAULT_ANSIBLE_PORT}: {latency_txt}.\n"
            ),
        )
        inventory_path = write_inventory()
        from app.inventory.generator import inventory_info

        info = inventory_info()
        repository.update_progress(
            sync_uuid,
            progress=24,
            current_task="Gerando playbook dinamico do usuario",
            append_logs=(
                f"[sync] Inventario Ansible atualizado em '{inventory_path}'"
                f" com host_count={info['host_count']}.\n"
            ),
        )

        playbook_gen_start = time.perf_counter()
        try:
            enabled_tools = service._playbook_repository.list_tools(
                int(user_id), enabled_only=True
            )
            # total_tasks vem do MESMO render que gera o YAML (chamado de novo
            # abaixo, sem efeito colateral) — é o denominador real do progresso
            # ao vivo, em vez de um chute.
            total_ansible_tasks = max(
                service._playbook_generator.render_yaml_only(enabled_tools).total_tasks,
                1,
            )
            dynamic_pb_path = service._playbook_generator.generate_and_save(
                int(user_id),
                enabled_tools,
                suffix=str(machine_uuid).replace("-", "_"),
            )
        except PlaybookGenerationError as exc:
            logger.warning(
                "sync.playbook.invalid user=%s sync=%s error=%s",
                user_id,
                sync_uuid,
                exc,
            )
            repository.mark_failed(
                sync_uuid,
                error_message=(
                    "Playbook inválido: corrija as ferramentas em Configurações "
                    f"({exc!s}) e sincronize novamente."
                ),
                started_at_iso=started_at_iso,
            )
            return
        except Exception as exc:
            logger.exception(
                "sync.playbook.generate.failed user=%s sync=%s", user_id, sync_uuid
            )
            repository.mark_failed(
                sync_uuid,
                error_message=f"Falha ao gerar playbook dinâmico: {exc}",
                started_at_iso=started_at_iso,
            )
            return

        if is_eval_mode():
            # Avaliação do TCC (E2): custo de montar o playbook dinâmico
            # (leitura das ferramentas + render + gravação em disco).
            repository.set_metrics(
                sync_uuid,
                {"playbook_generation_s": round(time.perf_counter() - playbook_gen_start, 4)},
            )

        repository.update_progress(
            sync_uuid,
            progress=26,
            current_task="Playbook gerado, iniciando Ansible",
            append_logs=(
                f"[sync] Playbook dinâmico gerado em {dynamic_pb_path}"
                f" ({len(enabled_tools)} ferramentas habilitadas).\n"
            ),
        )

        runner = service._ansible_runner_factory()
        limit_alias = str(machine.machine_uuid)

        # Progresso EM TEMPO REAL: a task callback dispara assim que o Ansible
        # imprime "TASK [...]" no stdout (streaming — ver app/ansible/runner.py),
        # não depois que o playbook inteiro termina. Antes disso, uma
        # sincronização de 20+ minutos deixava a UI travada em ~26% o tempo
        # todo e só "animava" retroativamente no último segundo.
        seen_tasks = {"count": 0}
        # (nome, instante) de cada TASK: base do tempo por ferramenta.
        task_marks: list[tuple[str, float]] = []

        def _on_task_live(task_name: str) -> None:
            task_marks.append((task_name, time.monotonic()))
            seen_tasks["count"] += 1
            pct = 26 + min(72, int((seen_tasks["count"] / total_ansible_tasks) * 72))
            repository.update_progress(
                sync_uuid,
                progress=pct,
                current_task=task_name,
                append_logs=f"[task] {task_name}\n",
            )

        try:
            extra_vars = {
                "sync_uuid": sync_uuid,
                "machine_uuid": machine_uuid,
                "user_id": int(user_id),
                "target_host": machine.hostname,
                "target_ip": machine.ip,
                "target_mac": getattr(machine, "mac_address", None),
            }
            result = runner.run_playbook(
                playbook_path=dynamic_pb_path,
                limit=limit_alias,
                extra_vars=extra_vars,
                timeout_seconds=1800,
                verbosity=1,
                on_task=_on_task_live,
            )
        except Exception as exc:
            logger.exception("sync.ansible.exception sync=%s", sync_uuid)
            repository.mark_failed(
                sync_uuid,
                error_message=f"Falha ao invocar o runner do Ansible: {exc}",
                started_at_iso=started_at_iso,
            )
            return

        summary = _summary_from_result(result)

        # Toda task de instalação tem ignore_errors+failed_when:false de
        # propósito (uma ferramenta não pode derrubar a sincronização inteira),
        # o que também significa que `result.success` (exit code do Ansible)
        # não prova que as ferramentas foram instaladas — só que o Ansible
        # rodou até o fim. A prova real está na task de validação final, que
        # este parser lê.
        tool_outcomes = parse_tool_outcomes(getattr(result, "stdout", []) or [], enabled_tools)
        run_end = time.monotonic()
        durations = compute_tool_durations(task_marks, run_end, enabled_tools)
        tool_results_payload = []
        for outcome in tool_outcomes:
            item = outcome.to_dict()
            item["duration_seconds"] = durations.get(outcome.name)
            tool_results_payload.append(item)
        repository.set_metrics(
            sync_uuid,
            {
                "tools_enabled": len(enabled_tools),
                "ansible_ping_s": compute_ansible_ping_seconds(task_marks, run_end),
                "ansible_s": (
                    round(run_end - task_marks[0][1], 2) if task_marks else None
                ),
                "install_methods": {
                    t.name: getattr(t.install_method, "value", t.install_method)
                    for t in enabled_tools
                },
            },
        )
        any_tool_failed = any(o.status == "failed" for o in tool_outcomes)

        if getattr(result, "success", False):
            final_status = "completed_with_errors" if any_tool_failed else "completed"
            repository.mark_completed(
                sync_uuid,
                logs=summary,
                started_at_iso=started_at_iso,
                status=final_status,
                tool_results=tool_results_payload,
            )
            logger.info(
                "sync.completed sync=%s machine=%s user=%s status=%s ferramentas_falhas=%d",
                sync_uuid,
                machine_uuid,
                user_id,
                final_status,
                sum(1 for o in tool_outcomes if o.status == "failed"),
            )
            return

        error_message = (
            getattr(result, "error_message", None)
            or "Playbook do Ansible retornou falha."
        )
        repository.mark_failed(
            sync_uuid,
            error_message=error_message,
            logs=summary,
            started_at_iso=started_at_iso,
            tool_results=tool_results_payload,
        )
        logger.warning(
            "sync.failed sync=%s machine=%s user=%s exit_code=%s error=%s",
            sync_uuid,
            machine_uuid,
            user_id,
            getattr(result, "exit_code", None),
            error_message,
        )
    except SyncJobNotFoundError:
        raise
    except Exception as exc:
        logger.exception(
            "sync.unhandled.failure sync=%s user=%s", sync_uuid, user_id
        )
        try:
            repository.mark_failed(
                sync_uuid,
                error_message=f"Falha inesperada: {exc}",
                started_at_iso=started_at_iso,
            )
        except Exception:
            logger.exception("sync.mark_failed.failed sync=%s", sync_uuid)
