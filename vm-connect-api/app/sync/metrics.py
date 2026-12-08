"""Métricas de uma sincronização usadas no protocolo de testes (rodadas).

- `measure_tcp_latency`: latência de rede pura servidor -> máquina, medida
  como o tempo de abrir uma conexão TCP na porta do SSH (sem autenticar).
- `compute_tool_durations`: quanto tempo cada ferramenta levou, a partir dos
  instantes em que o Ansible começou cada TASK (o mesmo callback `on_task`
  que alimenta o progresso ao vivo).
- `compute_ansible_ping_seconds`: duração das tasks "01." (win_ping/SSH), que
  inclui o handshake SSH — o custo de "chegar" na máquina via Ansible.
"""
from __future__ import annotations

import socket
import time
from typing import Iterable, Optional, Sequence

from app.sync.tool_outcomes import _VALIDATION_TASK_NAME, _install_task_name

TaskMark = tuple[str, float]  # (nome da task, time.monotonic() no início)


def measure_tcp_latency(
    host: str, port: int = 22, *, attempts: int = 3, timeout: float = 2.0
) -> dict:
    """Abre `attempts` conexões TCP e devolve média/mín/máx em ms.

    Para na primeira falha: se a máquina não responde, repetir só somaria
    timeouts e atrasaria a sincronização inteira."""
    samples: list[float] = []
    error: Optional[str] = None
    for _ in range(max(1, attempts)):
        start = time.perf_counter()
        try:
            with socket.create_connection((host, int(port)), timeout=timeout):
                pass
        except OSError as exc:
            error = f"{type(exc).__name__}: {exc}"[:200]
            break
        samples.append((time.perf_counter() - start) * 1000.0)
    result: dict = {
        "host": host,
        "port": int(port),
        "attempts": max(1, attempts),
        "ok": len(samples),
        "avg_ms": None,
        "min_ms": None,
        "max_ms": None,
        "error": error,
    }
    if samples:
        result["avg_ms"] = round(sum(samples) / len(samples), 2)
        result["min_ms"] = round(min(samples), 2)
        result["max_ms"] = round(max(samples), 2)
    return result


def compute_ansible_ping_seconds(
    marks: Sequence[TaskMark], end: float
) -> Optional[float]:
    """Do início da primeira task "01." até o início da primeira task seguinte
    que não seja "01." (ou o fim da execução)."""
    first = next((i for i, (name, _) in enumerate(marks) if name.startswith("01.")), None)
    if first is None:
        return None
    stop = end
    for name, t in marks[first + 1 :]:
        if not name.startswith("01."):
            stop = t
            break
    return round(max(0.0, stop - marks[first][1]), 2)


def compute_tool_durations(
    marks: Sequence[TaskMark], end: float, tools: Iterable
) -> dict[str, float]:
    """{tool.name: segundos}. A ferramenta conta do início da sua task de
    instalação até o início da instalação da próxima ferramenta (ou da
    validação final) — inclui variáveis de ambiente e atalho dela."""
    tools = list(tools)
    first_index: dict[str, int] = {}
    for i, (name, _) in enumerate(marks):
        first_index.setdefault(name, i)

    boundaries: list[tuple[str, int]] = []  # (tool.name, índice da task de instalação)
    for tool in tools:
        task_name = _install_task_name(tool)
        if task_name and task_name in first_index:
            boundaries.append((tool.name, first_index[task_name]))
    boundaries.sort(key=lambda b: b[1])

    validation_index = first_index.get(_VALIDATION_TASK_NAME)
    durations: dict[str, float] = {}
    for pos, (tool_name, idx) in enumerate(boundaries):
        if pos + 1 < len(boundaries):
            stop = marks[boundaries[pos + 1][1]][1]
        elif validation_index is not None and validation_index > idx:
            stop = marks[validation_index][1]
        else:
            stop = end
        durations[tool_name] = round(max(0.0, stop - marks[idx][1]), 2)
    return durations
