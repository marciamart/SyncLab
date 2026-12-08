"""Lê o STDOUT do `ansible-playbook` (guardado nos logs da sincronização e
devolvido por GET /api/v1/sync/{id}) e extrai:

- o PLAY RECAP por host (ok/changed/unreachable/failed/skipped/rescued/ignored);
- o status de cada TASK por host (ok|changed|skipped|failed|unreachable).

Sem dependência do backend: os scripts de avaliação rodam no host.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Optional

_TASK_RE = re.compile(r"^TASK\s*\[(?P<name>.+)\]\s*\**\s*$")
_RESULT_RE = re.compile(
    r"^(?P<status>ok|changed|skipping|fatal|failed|unreachable):\s*\[(?P<host>[^\]]+)\]"
    r"(?::\s*(?P<suffix>FAILED!|UNREACHABLE!))?(?:\s*=>\s*(?P<json>\{.*\}))?\s*$"
)
_RECAP_HEADER_RE = re.compile(r"^PLAY RECAP\s*\**\s*$")
_RECAP_LINE_RE = re.compile(r"^(?P<host>\S+)\s*:\s*(?P<stats>(?:\w+=\d+\s*)+)$")

RECAP_KEYS = ("ok", "changed", "unreachable", "failed", "skipped", "rescued", "ignored")

_STATUS_MAP = {
    "ok": "ok",
    "changed": "changed",
    "skipping": "skipped",
    "fatal": "failed",
    "failed": "failed",
    "unreachable": "unreachable",
}


@dataclass
class TaskResult:
    task: str
    host: str
    status: str  # ok | changed | skipped | failed | unreachable
    ignored: bool = False
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def message(self) -> str:
        for key in ("msg", "stderr", "reason"):
            value = self.data.get(key)
            if value:
                return str(value).strip()[:300]
        return ""


def parse_recap(text: str) -> dict[str, dict[str, int]]:
    """{host: {ok, changed, unreachable, failed, skipped, rescued, ignored}}"""
    recap: dict[str, dict[str, int]] = {}
    in_recap = False
    for raw in (text or "").splitlines():
        line = raw.strip()
        if _RECAP_HEADER_RE.match(line):
            in_recap = True
            continue
        if not in_recap:
            continue
        if not line:
            if recap:
                in_recap = False
            continue
        m = _RECAP_LINE_RE.match(line)
        if not m:
            if recap:
                in_recap = False
            continue
        stats = {k: 0 for k in RECAP_KEYS}
        for pair in m.group("stats").split():
            key, _, value = pair.partition("=")
            stats[key] = int(value)
        recap[m.group("host")] = stats
    return recap


def parse_tasks(text: str) -> list[TaskResult]:
    """Status de cada task por host, na ordem do log. Em tasks com loop, vale
    a primeira linha de resultado do host (o resumo do loop vem depois e é o
    mesmo status agregado na prática)."""
    results: list[TaskResult] = []
    current: Optional[str] = None
    seen: set[tuple[str, str]] = set()
    lines = (text or "").splitlines()
    for idx, raw in enumerate(lines):
        line = raw.rstrip()
        tm = _TASK_RE.match(line.strip())
        if tm:
            current = tm.group("name").strip()
            continue
        if current is None:
            continue
        rm = _RESULT_RE.match(line.strip())
        if not rm:
            continue
        host = rm.group("host")
        key = (current, host)
        if key in seen:
            continue
        seen.add(key)
        data: dict[str, Any] = {}
        if rm.group("json"):
            try:
                data = json.loads(rm.group("json"))
            except Exception:
                data = {}
        ignored = any(
            nxt.strip() == "...ignoring" for nxt in lines[idx + 1 : idx + 3]
        )
        status = _STATUS_MAP[rm.group("status")]
        if rm.group("suffix") == "UNREACHABLE!":  # "fatal: [h]: UNREACHABLE!"
            status = "unreachable"
        results.append(
            TaskResult(
                task=current,
                host=host,
                status=status,
                ignored=ignored,
                data=data,
            )
        )
    return results


def install_task_name(tool: dict[str, Any]) -> Optional[str]:
    """Mesmo nome de task que o gerador de playbook usa para a ferramenta.
    Espelho de `vm-connect-api/app/sync/tool_outcomes.py::_install_task_name`
    (há teste garantindo que os dois concordam)."""
    method = tool.get("install_method")
    method = getattr(method, "value", method)
    if tool.get("name") == "chocolatey" and tool.get("fixed"):
        return "03. Instalar Chocolatey (gerenciador de pacotes)"
    display = tool.get("display_name")
    if method == "chocolatey":
        pkg = tool.get("package_name") or tool.get("name")
        return f"Instalar via Chocolatey: {display} ({pkg})"
    if method == "zip":
        return f"Extrair ZIP: {display} -> {tool.get('install_path')}"
    if method == "msi":
        return f"Instalar MSI: {display}"
    if method == "exe":
        return f"Instalar EXE: {display}"
    return None


def sum_recap(recaps: list[dict[str, int]]) -> dict[str, int]:
    total = {k: 0 for k in RECAP_KEYS}
    for r in recaps:
        for k in RECAP_KEYS:
            total[k] += int(r.get(k, 0))
    return total
