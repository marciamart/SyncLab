"""E2 - Sincronização: eficácia, eficiência, escalabilidade e idempotência.

Para cada cenário N (nº de VMs) e cada repetição:
  1. desliga as VMs fora do cenário; restaura o checkpoint `pos-onboarding`
     nas N VMs, liga e espera um heartbeat NOVO de cada uma;
  2. dispara a sincronização em lote pela API (rodada de teste, POST /api/v1/test-runs);
  3. coleta tempos, PLAY RECAP e status por task/ferramenta;
  4. reexecução: dispara a mesma sincronização de novo SEM restaurar (idempotência).

Saídas (anexadas, retomável):
  results/raw/e2_sync_runs.csv   - um lote (rodada) por linha
  results/raw/e2_sync_tasks.csv  - uma ferramenta por host por lote

Uso:
  python e2_sync.py                          # bateria completa do eval_config.json
  python e2_sync.py --cenarios 1 --reps 1    # ensaio
  python e2_sync.py --sem-restaurar          # não mexe nas VMs (ensaio com VMs já ligadas)
"""
from __future__ import annotations

import argparse
import statistics
import sys
import time
from typing import Any, Optional

from env_metadata import write_environment
from lib.ansible_log import install_task_name, parse_recap, parse_tasks, sum_recap
from lib.api import SyncLabAPI, find_machine
from lib.common import (
    EVAL_DIR, RAW_DIR, append_rows, fmt_bool, iso, load_config, load_dotenv, log, new_run_id,
    parse_iso, read_rows, utc_now,
)
from lib.hypervisor import Hypervisor
from prepare_playbook import playbook_fingerprint

RUNS_CSV = RAW_DIR / "e2_sync_runs.csv"
TASKS_CSV = RAW_DIR / "e2_sync_tasks.csv"
NOTAS = EVAL_DIR / "results" / "notas_validade.md"

RUN_COLUMNS = [
    # protocolo
    "run_id", "experiment", "n_vms", "repetition", "execucao", "timestamp_start", "timestamp_end",
    "tempo_total_s", "tempo_geracao_playbook_s", "hosts_ok", "hosts_falha",
    # extras
    "environment_run_id", "rodada_id", "rodada_nome", "playbook_fingerprint", "hosts", "status_jobs",
    "tempo_sync_medio_host_s", "tempo_ansible_medio_host_s",
    "recap_ok", "recap_changed", "recap_unreachable", "recap_failed", "recap_skipped",
    "changed_tarefas_instalacao",
    "ferramentas_total", "ferramentas_instaladas", "ferramentas_ja_instaladas",
    "ferramentas_falhas", "ferramentas_desconhecidas",
    "idempotente_recap", "idempotente_ferramentas", "tempo_espera_online_s", "observacao",
]
TASK_COLUMNS = [
    # protocolo
    "run_id", "host", "ferramenta", "status", "tempo_tarefa_s", "mensagem_erro",
    # extras
    "experiment", "n_vms", "repetition", "execucao", "status_validacao", "metodo", "task_ansible",
]

_DONE_STATUSES = {"completed", "completed_with_errors", "failed"}


# --------------------------------------------------------------------------- VMs
def _note_incident(text: str) -> None:
    NOTAS.parent.mkdir(parents=True, exist_ok=True)
    with NOTAS.open("a", encoding="utf-8") as fh:
        fh.write(f"- {iso(utc_now())} [E2] {text}\n")
    log(f"incidente registrado em notas_validade.md: {text}")


def prepare_vms(api: SyncLabAPI, hv: Hypervisor, cfg: dict, scenario_vms: list[dict]) -> float:
    """Restaura `pos-onboarding` e espera um heartbeat novo de cada VM.
    Devolve o tempo de espera (s) desde o religamento até todas online."""
    snap = cfg["snapshots"]["pos_onboarding"]
    in_scenario = {vm["name"] for vm in scenario_vms}
    for vm in cfg["vms"]:
        hv.turn_off(vm["name"])
        if vm["name"] not in in_scenario:
            log(f"{vm['name']}: desligada (fora do cenário)")

    # Lido com as VMs desligadas: qualquer mudança depois disto é heartbeat
    # da VM restaurada. Compara por diferença (e não por "maior que") porque o
    # last_seen vem do relógio da VM, que volta no tempo ao restaurar.
    machines = api.machines()
    baseline = {vm["name"]: (find_machine(machines, vm) or {}).get("last_seen") for vm in scenario_vms}

    for vm in scenario_vms:
        hv.restore_snapshot(vm["name"], snap)
        log(f"{vm['name']}: checkpoint '{snap}' restaurado")
    t_boot = utc_now()
    for vm in scenario_vms:
        hv.start(vm["name"])
        log(f"{vm['name']}: ligada")

    timeout = cfg["e2"]["timeout_online_s"]
    pending = {vm["name"] for vm in scenario_vms}
    deadline = time.monotonic() + timeout
    while pending and time.monotonic() < deadline:
        time.sleep(5)
        machines = api.machines()
        for vm in scenario_vms:
            if vm["name"] not in pending:
                continue
            m = find_machine(machines, vm) or {}
            if m.get("last_seen") and m.get("last_seen") != baseline[vm["name"]] and m.get("is_online"):
                pending.discard(vm["name"])
                log(f"{vm['name']}: heartbeat novo recebido (last_seen={m.get('last_seen')})")
    if pending:
        raise TimeoutError(f"VMs sem heartbeat novo após {timeout}s: {sorted(pending)}")
    waited = (utc_now() - t_boot).total_seconds()
    settle = cfg["e2"].get("espera_apos_online_s", 0)
    if settle:
        log(f"aguardando {settle}s para o boot assentar")
        time.sleep(settle)
    return round(waited, 1)


# --------------------------------------------------------------------------- coleta
def _seconds(a: Any, b: Any) -> Optional[float]:
    ta, tb = parse_iso(a), parse_iso(b)
    if ta is None or tb is None:
        return None
    return round((tb - ta).total_seconds(), 3)


def _mean(values: list[Optional[float]]) -> Optional[float]:
    vals = [v for v in values if v is not None]
    return round(statistics.fmean(vals), 4) if vals else None


def wait_run(api: SyncLabAPI, run_id: str, timeout_s: int, poll_s: int) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    last_progress = ""
    while True:
        detail = api.test_run(run_id)
        jobs = detail.get("jobs") or []
        progress = " ".join(f"{j.get('hostname')}:{j.get('progress')}%" for j in jobs)
        if progress != last_progress:
            log(f"  progresso {progress}")
            last_progress = progress
        if detail.get("status") == "finished" and all(j.get("status") in _DONE_STATUSES for j in jobs):
            return detail
        if time.monotonic() > deadline:
            raise TimeoutError(f"rodada {run_id} não terminou em {timeout_s}s")
        time.sleep(poll_s)


def collect(
    api: SyncLabAPI,
    detail: dict[str, Any],
    tools: list[dict[str, Any]],
    base: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Monta a linha do lote e as linhas por ferramenta a partir da rodada."""
    jobs = detail.get("jobs") or []
    skipped = detail.get("skipped_machines") or []
    tools_by_name = {t["name"]: t for t in tools}

    recaps, gen_times, host_times, ansible_times, task_rows = [], [], [], [], []
    hosts_ok = 0
    changed_install = 0
    counts = {"installed": 0, "already_installed": 0, "failed": 0, "unknown": 0}
    statuses = []

    for job in jobs:
        status = api.sync_status(job["sync_id"])
        logs = status.get("logs") or ""
        metrics = status.get("metrics") or {}
        host = job.get("hostname") or job["machine_uuid"]
        statuses.append(f"{host}={job.get('status')}")
        host_recap = parse_recap(logs).get(job["machine_uuid"]) or next(iter(parse_recap(logs).values()), None)
        if host_recap:
            recaps.append(host_recap)
        gen_times.append(metrics.get("playbook_generation_s"))
        host_times.append(_seconds(job.get("started_at"), job.get("finished_at")))
        ansible_times.append(metrics.get("ansible_s"))

        if (
            job.get("status") == "completed"
            and host_recap is not None
            and host_recap["unreachable"] == 0
            and host_recap["failed"] == 0
        ):
            hosts_ok += 1

        task_status = {t.task: t for t in parse_tasks(logs)}
        for tr in job.get("tool_results") or []:
            counts[tr.get("status", "unknown")] = counts.get(tr.get("status", "unknown"), 0) + 1
            tool = tools_by_name.get(tr["name"], {"name": tr["name"], "display_name": tr.get("display_name")})
            tname = install_task_name(tool)
            ans = task_status.get(tname) if tname else None
            if ans is not None and ans.status == "changed":
                changed_install += 1
            task_rows.append({
                **{k: base[k] for k in ("experiment", "n_vms", "repetition", "execucao")},
                "run_id": base["run_id"],
                "host": host,
                "ferramenta": tr["name"],
                "status": ans.status if ans else "",
                "tempo_tarefa_s": tr.get("duration_seconds"),
                "mensagem_erro": (tr.get("message") or (ans.message if ans and ans.status == "failed" else "")),
                "status_validacao": tr.get("status"),
                "metodo": (tool.get("install_method") or ""),
                "task_ansible": tname or "",
            })

    for sk in skipped:
        statuses.append(f"{sk.get('hostname') or sk.get('machine_uuid')}=skipped")

    recap = sum_recap(recaps)
    starts = [parse_iso(j.get("started_at")) for j in jobs if j.get("started_at")]
    ends = [parse_iso(j.get("finished_at")) for j in jobs if j.get("finished_at")]
    makespan = round((max(ends) - min(starts)).total_seconds(), 3) if starts and ends else None
    total_tools = sum(counts.values())
    row = {
        **base,
        "rodada_id": detail.get("id"),
        "rodada_nome": detail.get("name"),
        "hosts": len(jobs) + len(skipped),
        "status_jobs": ";".join(statuses),
        "tempo_total_s": makespan,
        "tempo_geracao_playbook_s": _mean(gen_times),
        "tempo_sync_medio_host_s": _mean(host_times),
        "tempo_ansible_medio_host_s": _mean(ansible_times),
        "hosts_ok": hosts_ok,
        "hosts_falha": len(jobs) + len(skipped) - hosts_ok,
        "recap_ok": recap["ok"],
        "recap_changed": recap["changed"],
        "recap_unreachable": recap["unreachable"],
        "recap_failed": recap["failed"],
        "recap_skipped": recap["skipped"],
        "changed_tarefas_instalacao": changed_install,
        "ferramentas_total": total_tools,
        "ferramentas_instaladas": counts["installed"],
        "ferramentas_ja_instaladas": counts["already_installed"],
        "ferramentas_falhas": counts["failed"],
        "ferramentas_desconhecidas": counts["unknown"],
    }
    if base["execucao"] == "reexecucao":
        row["idempotente_recap"] = fmt_bool(recap["changed"] == 0 and recap["failed"] == 0 and bool(recaps))
        row["idempotente_ferramentas"] = fmt_bool(
            total_tools > 0 and counts["already_installed"] == total_tools and hosts_ok == row["hosts"]
        )
    if any(g is None for g in gen_times) and jobs:
        row["observacao"] = (row.get("observacao") or "") + " sem playbook_generation_s (SYNCLAB_EVAL_MODE desligado no backend?)"
    return row, task_rows


# --------------------------------------------------------------------------- lote
def run_batch(
    api: SyncLabAPI, cfg: dict, scenario_vms: list[dict], n: int, rep: int, execucao: str,
    env_run_id: str, fingerprint: str, wait_online_s: Optional[float],
) -> dict[str, Any]:
    tools = api.playbook_tools()
    current_fp = playbook_fingerprint(tools)
    if current_fp != fingerprint:
        raise RuntimeError(
            f"O playbook mudou durante a bateria (fingerprint {fingerprint} -> {current_fp}). "
            "Rode prepare_playbook.py e reinicie a bateria."
        )
    machines = api.machines()
    uuids = []
    for vm in scenario_vms:
        m = find_machine(machines, vm)
        if m is None:
            raise RuntimeError(f"VM {vm['name']} não encontrada na API")
        uuids.append(m["machine_uuid"])

    run_id = new_run_id()
    name = f"E2 N={n} r{rep} {execucao}"
    log(f"lote {name} (run_id={run_id})")
    t0 = utc_now()
    created = api.create_test_run(name, uuids, notes=f"avaliacao TCC run_id={run_id}")
    detail = wait_run(api, created["id"], cfg["e2"]["timeout_sincronizacao_s"], cfg["e2"]["intervalo_poll_s"])
    t1 = utc_now()

    base = {
        "run_id": run_id, "experiment": "E2", "n_vms": n, "repetition": rep, "execucao": execucao,
        "timestamp_start": iso(t0), "timestamp_end": iso(t1), "environment_run_id": env_run_id,
        "playbook_fingerprint": fingerprint, "tempo_espera_online_s": wait_online_s, "observacao": "",
    }
    row, task_rows = collect(api, detail, tools, base)
    append_rows(RUNS_CSV, RUN_COLUMNS, [row])
    append_rows(TASKS_CSV, TASK_COLUMNS, task_rows)
    log(
        f"  fim: tempo_total={row['tempo_total_s']}s hosts_ok={row['hosts_ok']}/{row['hosts']} "
        f"ferramentas inst={row['ferramentas_instaladas']} ja={row['ferramentas_ja_instaladas']} "
        f"falhas={row['ferramentas_falhas']} recap_changed={row['recap_changed']}"
    )
    return row


def _done_pairs() -> set[tuple[int, int]]:
    rows = read_rows(RUNS_CSV)
    by_pair: dict[tuple[int, int], set[str]] = {}
    for r in rows:
        by_pair.setdefault((int(r["n_vms"]), int(r["repetition"])), set()).add(r["execucao"])
    return {p for p, ex in by_pair.items() if {"primeira", "reexecucao"} <= ex}


def _drop_orphans(done: set[tuple[int, int]]) -> None:
    """Uma 'primeira' sem 'reexecucao' (bateria interrompida) é descartada:
    o par será refeito do zero, a partir do checkpoint."""
    rows = read_rows(RUNS_CSV)
    orphans = {r["run_id"] for r in rows if (int(r["n_vms"]), int(r["repetition"])) not in done}
    if not orphans:
        return
    RUNS_CSV.unlink()
    append_rows(RUNS_CSV, RUN_COLUMNS, [r for r in rows if r["run_id"] not in orphans])
    tasks = read_rows(TASKS_CSV)
    if TASKS_CSV.exists():
        TASKS_CSV.unlink()
    append_rows(TASKS_CSV, TASK_COLUMNS, [t for t in tasks if t["run_id"] not in orphans])
    _note_incident(f"lotes incompletos descartados para refazer o par (run_ids {sorted(orphans)})")


# --------------------------------------------------------------------------- main
def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cenarios", type=int, nargs="*", help="valores de N (padrão: config)")
    parser.add_argument("--reps", type=int, help="repetições por cenário (padrão: config)")
    parser.add_argument("--sem-restaurar", action="store_true",
                        help="não restaura checkpoints (ensaio; resultado NÃO vale para a bateria)")
    parser.add_argument("--pular-check", action="store_true", help="não roda o check_env antes")
    args = parser.parse_args()

    load_dotenv()
    cfg = load_config()
    if args.sem_restaurar:
        # Ensaio: fica em arquivos separados para nunca contaminar a bateria.
        global RUNS_CSV, TASKS_CSV
        RUNS_CSV = RAW_DIR / "e2_sync_runs_ensaio.csv"
        TASKS_CSV = RAW_DIR / "e2_sync_tasks_ensaio.csv"
        log(f"modo ensaio: gravando em {RUNS_CSV.name} / {TASKS_CSV.name}")
    cenarios = args.cenarios or cfg["e2"]["cenarios_n_vms"]
    reps = args.reps or cfg["e2"]["repeticoes"]
    if max(cenarios) > len(cfg["vms"]):
        sys.exit(f"cenário N={max(cenarios)} maior que o número de VMs no config ({len(cfg['vms'])}).")

    api = SyncLabAPI(cfg["api_url"])
    if not api.health():
        sys.exit(f"API {cfg['api_url']} fora do ar.")
    hv = Hypervisor.from_config(cfg)

    if not args.pular_check:
        from check_env import run_checks

        log("verificando o ambiente (check_env)...")
        if not run_checks(cfg, [vm["name"] for vm in cfg["vms"][: max(cenarios)]], quiet=True):
            sys.exit("check_env falhou. Corrija o ambiente (ou use --pular-check conscientemente).")

    tools = api.playbook_tools()
    fingerprint = playbook_fingerprint(tools)
    env_run_id, _ = write_environment(
        "E2", api=api, hypervisor=hv,
        extra={"playbook_fingerprint": fingerprint, "cenarios": cenarios, "repeticoes": reps,
               "sem_restaurar": args.sem_restaurar},
    )

    done = _done_pairs()
    _drop_orphans(done)
    for n in cenarios:
        scenario_vms = cfg["vms"][:n]
        for rep in range(1, reps + 1):
            if (n, rep) in done:
                log(f"N={n} rep={rep}: já registrado, pulando")
                continue
            try:
                waited = None if args.sem_restaurar else prepare_vms(api, hv, cfg, scenario_vms)
                run_batch(api, cfg, scenario_vms, n, rep, "primeira", env_run_id, fingerprint, waited)
                run_batch(api, cfg, scenario_vms, n, rep, "reexecucao", env_run_id, fingerprint, None)
            except (TimeoutError, RuntimeError) as exc:
                _note_incident(f"N={n} rep={rep}: {exc}")
                sys.exit(f"bateria interrompida: {exc}. Corrija e rode de novo (o script retoma).")
    log("bateria E2 concluída.")


if __name__ == "__main__":
    main()
