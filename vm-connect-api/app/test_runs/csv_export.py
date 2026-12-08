"""Monta os CSVs do protocolo de testes.

Formato pensado para abrir direto no Excel em português: separador `;`,
decimal com vírgula e UTF-8 com BOM (sem o BOM o Excel estraga os acentos).
Horários no fuso do laboratório (padrão UTC-3, Fortaleza; ajuste com
SYNCLAB_TZ_OFFSET_HOURS).

- execucoes.csv: uma linha por máquina por rodada
- ferramentas.csv: uma linha por ferramenta por execução
"""
from __future__ import annotations

import csv
import io
import os
import threading
from datetime import timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from app.auth.security import parse_datetime

EXECUTION_COLUMNS = [
    "rodada", "rodada_id", "sync_id", "hostname", "ip", "mac", "sistema", "versao_so",
    "status", "inicio", "fim", "duracao_s", "ferramentas_total", "instaladas",
    "ja_instaladas", "falhas", "desconhecidas", "taxa_sucesso_pct",
    "latencia_tcp_media_ms", "latencia_tcp_min_ms", "latencia_tcp_max_ms",
    "ping_ansible_s", "tempo_ansible_s", "erro",
]
TOOL_COLUMNS = [
    "rodada", "rodada_id", "sync_id", "hostname", "ferramenta", "nome_exibicao",
    "metodo", "status", "duracao_s", "mensagem",
]

_DISK_LOCK = threading.Lock()


def _tz() -> timezone:
    try:
        hours = float(os.getenv("SYNCLAB_TZ_OFFSET_HOURS", "-3"))
    except ValueError:
        hours = -3.0
    return timezone(timedelta(hours=hours))


def _fmt_time(value: Any) -> str:
    parsed = parse_datetime(value)
    if parsed is None:
        return ""
    return parsed.astimezone(_tz()).strftime("%Y-%m-%d %H:%M:%S")


def _num(value: Any) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, float):
        return f"{value:.2f}".replace(".", ",")
    return str(value)


def _error_line(job: dict[str, Any]) -> str:
    if job.get("status") != "failed":
        return ""
    for line in (job.get("logs") or "").splitlines():
        if line.startswith("ERROR:"):
            return line[len("ERROR:"):].strip()[:300]
    return ""


def execution_row(run: dict[str, Any], job: dict[str, Any]) -> dict[str, str]:
    metrics = job.get("metrics") or {}
    snap = metrics.get("machine_snapshot") or {}
    latency = metrics.get("tcp_latency") or {}
    tools = job.get("tool_results") or []
    counts = {s: sum(1 for t in tools if t.get("status") == s)
              for s in ("installed", "already_installed", "failed", "unknown")}
    total = metrics.get("tools_enabled", len(tools) or None)
    ok = counts["installed"] + counts["already_installed"]
    rate = round(ok * 100.0 / total, 2) if total else None
    return {
        "rodada": run.get("name", ""),
        "rodada_id": run.get("id", ""),
        "sync_id": job.get("sync_uuid", ""),
        "hostname": snap.get("hostname") or job.get("hostname", ""),
        "ip": snap.get("ip", ""),
        "mac": snap.get("mac", ""),
        "sistema": snap.get("os", ""),
        "versao_so": snap.get("os_version", ""),
        "status": job.get("status", ""),
        "inicio": _fmt_time(job.get("started_at")),
        "fim": _fmt_time(job.get("finished_at")),
        "duracao_s": _num(job.get("execution_time")),
        "ferramentas_total": _num(total),
        "instaladas": _num(counts["installed"]) if tools else "",
        "ja_instaladas": _num(counts["already_installed"]) if tools else "",
        "falhas": _num(counts["failed"]) if tools else "",
        "desconhecidas": _num(counts["unknown"]) if tools else "",
        "taxa_sucesso_pct": _num(float(rate)) if rate is not None and tools else "",
        "latencia_tcp_media_ms": _num(latency.get("avg_ms")),
        "latencia_tcp_min_ms": _num(latency.get("min_ms")),
        "latencia_tcp_max_ms": _num(latency.get("max_ms")),
        "ping_ansible_s": _num(metrics.get("ansible_ping_s")),
        "tempo_ansible_s": _num(metrics.get("ansible_s")),
        "erro": _error_line(job),
    }


def skipped_row(run: dict[str, Any], skipped: dict[str, Any]) -> dict[str, str]:
    row = {col: "" for col in EXECUTION_COLUMNS}
    row.update(
        rodada=run.get("name", ""),
        rodada_id=run.get("id", ""),
        hostname=skipped.get("hostname") or skipped.get("machine_uuid", ""),
        status="skipped",
        inicio=_fmt_time(run.get("created_at")),
        erro=skipped.get("reason", ""),
    )
    return row


def tool_rows(run: dict[str, Any], job: dict[str, Any]) -> list[dict[str, str]]:
    metrics = job.get("metrics") or {}
    snap = metrics.get("machine_snapshot") or {}
    methods = metrics.get("install_methods") or {}
    rows = []
    for tool in job.get("tool_results") or []:
        rows.append({
            "rodada": run.get("name", ""),
            "rodada_id": run.get("id", ""),
            "sync_id": job.get("sync_uuid", ""),
            "hostname": snap.get("hostname") or job.get("hostname", ""),
            "ferramenta": tool.get("name", ""),
            "nome_exibicao": tool.get("display_name", ""),
            "metodo": methods.get(tool.get("name"), ""),
            "status": tool.get("status", ""),
            "duracao_s": _num(tool.get("duration_seconds")),
            "mensagem": (tool.get("message") or "")[:300],
        })
    return rows


def to_csv_text(columns: list[str], rows: Iterable[dict[str, str]]) -> str:
    buf = io.StringIO()
    buf.write("﻿")
    writer = csv.DictWriter(buf, fieldnames=columns, delimiter=";", lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def metrics_dir() -> Path:
    env = os.getenv("SYNCLAB_METRICS_DIR")
    if env:
        return Path(env)
    from app.database import DB_DIR

    return Path(DB_DIR).parent / "metrics"


def _append(path: Path, columns: list[str], rows: list[dict[str, str]]) -> None:
    if not rows:
        return
    new_file = not path.exists() or path.stat().st_size == 0
    with path.open("a", encoding="utf-8-sig" if new_file else "utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, delimiter=";", lineterminator="\r\n")
        if new_file:
            writer.writeheader()
        writer.writerows(rows)


def append_job_to_disk(job: dict[str, Any]) -> None:
    """Anexa a execução terminada aos CSVs em disco (cópia de conveniência;
    a fonte da verdade continua sendo o banco, exportável pela API)."""
    from app.test_runs.repository import TestRunRepository

    run = TestRunRepository().get(str(job["test_run_id"])) or {"id": job["test_run_id"]}
    folder = metrics_dir()
    with _DISK_LOCK:
        folder.mkdir(parents=True, exist_ok=True)
        _append(folder / "execucoes.csv", EXECUTION_COLUMNS, [execution_row(run, job)])
        _append(folder / "ferramentas.csv", TOOL_COLUMNS, tool_rows(run, job))


def append_skipped_to_disk(run: dict[str, Any], skipped: list[dict[str, Any]]) -> None:
    if not skipped:
        return
    folder = metrics_dir()
    with _DISK_LOCK:
        folder.mkdir(parents=True, exist_ok=True)
        _append(folder / "execucoes.csv", EXECUTION_COLUMNS, [skipped_row(run, s) for s in skipped])
