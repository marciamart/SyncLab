from __future__ import annotations

import socket
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.database import get_connection
from app.sync.metrics import (
    compute_ansible_ping_seconds,
    compute_tool_durations,
    measure_tcp_latency,
)
from app.test_runs import csv_export
from tests.test_sync import (  # noqa: F401 - sync_client é fixture
    _auth_token,
    _bearer,
    _register_machine,
    _seed_playbook_tools,
    sync_client,
)

_FAKE_LATENCY = {
    "host": "x", "port": 22, "attempts": 3, "ok": 3,
    "avg_ms": 1.5, "min_ms": 1.0, "max_ms": 2.0, "error": None,
}


@pytest.fixture()
def runs_client(
    sync_client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path  # noqa: F811
) -> Iterator[TestClient]:
    monkeypatch.setattr(
        "app.sync.service._default_latency_probe", lambda host, port: dict(_FAKE_LATENCY)
    )
    monkeypatch.setenv("SYNCLAB_METRICS_DIR", str(tmp_path / "metrics"))
    yield sync_client


# ---------- métricas puras ----------

def test_measure_tcp_latency_open_port() -> None:
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(5)
    try:
        result = measure_tcp_latency("127.0.0.1", server.getsockname()[1], attempts=3)
    finally:
        server.close()
    assert result["ok"] == 3
    assert result["error"] is None
    assert result["min_ms"] <= result["avg_ms"] <= result["max_ms"]


def test_measure_tcp_latency_closed_port_stops_at_first_failure() -> None:
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()  # porta livre e sem ninguém escutando
    result = measure_tcp_latency("127.0.0.1", port, attempts=3, timeout=1)
    assert result["ok"] == 0
    assert result["avg_ms"] is None
    assert result["error"]


def _tool(name: str, display: str, method: str, *, fixed: bool = False, pkg: str | None = None):
    return SimpleNamespace(
        name=name, display_name=display, install_method=method, fixed=fixed,
        package_name=pkg, install_path=None,
    )


def test_compute_tool_durations_and_ping() -> None:
    tools = [
        _tool("chocolatey", "Chocolatey", "chocolatey", fixed=True),
        _tool("git", "Git", "chocolatey", pkg="git"),
    ]
    marks = [
        ("01. Validar conectividade Windows via win_ping (WinRM/PSRP)", 0.0),
        ("01. Validar conectividade Windows via PowerShell (SSH)", 0.5),
        ("02. Garantir diretório temporário SyncLab (C:\\x)", 2.0),
        ("03. Instalar Chocolatey (gerenciador de pacotes)", 3.0),
        ("Instalar via Chocolatey: Git (git)", 10.0),
        ("Validação final - softwares instalados (caminhos completos, sem PATH)", 25.0),
    ]
    assert compute_tool_durations(marks, 30.0, tools) == {"chocolatey": 7.0, "git": 15.0}
    assert compute_ansible_ping_seconds(marks, 30.0) == 2.0


def test_compute_tool_durations_tool_never_started() -> None:
    tools = [_tool("git", "Git", "chocolatey", pkg="git")]
    assert compute_tool_durations([("01. ping", 0.0)], 5.0, tools) == {}
    assert compute_ansible_ping_seconds([], 5.0) is None


def test_csv_format_is_excel_ptbr() -> None:
    text = csv_export.to_csv_text(["a", "b"], [{"a": csv_export._num(1.5), "b": "x"}])
    assert text.startswith("\ufeff")
    assert text.splitlines()[0] == "\ufeffa;b"
    assert text.splitlines()[1] == "1,50;x"


# ---------- API ----------

def _wait_finished(client: TestClient, token: str, run_id: str) -> dict[str, Any]:
    body: dict[str, Any] = {}
    for _ in range(100):
        body = client.get(f"/api/v1/test-runs/{run_id}", headers=_bearer(token)).json()
        if body["status"] == "finished":
            return body
        time.sleep(0.05)
    raise AssertionError(f"rodada nao terminou: {body}")


def test_create_run_parallel_with_skipped_machine(runs_client: TestClient, tmp_path: Path) -> None:
    token, user_id = _auth_token(runs_client, "787878")
    _seed_playbook_tools(user_id)
    ready_a = _register_machine(runs_client, "11")
    ready_b = _register_machine(runs_client, "12")
    not_ready = _register_machine(runs_client, "13")
    with get_connection() as connection:
        connection.execute(
            "UPDATE machines SET bootstrap_completed = 0 WHERE machine_uuid = ?", (not_ready,)
        )
        connection.commit()

    resp = runs_client.post(
        "/api/v1/test-runs",
        headers=_bearer(token),
        json={"name": "Rodada 1", "notes": "teste", "machine_uuids": [ready_a, ready_b, not_ready]},
    )
    assert resp.status_code == 201, resp.text
    run = resp.json()
    assert run["machine_count"] == 3
    assert len(run["jobs"]) == 2
    assert [s["machine_uuid"] for s in run["skipped_machines"]] == [not_ready]

    done = _wait_finished(runs_client, token, run["id"])
    assert done["completed"] + done["completed_with_errors"] + done["failed"] == 2
    assert done["skipped"] == 1
    for job in done["jobs"]:
        assert job["latency_avg_ms"] == 1.5
        assert job["hostname"].startswith("LAB-PC-SYNC-")

    listed = runs_client.get("/api/v1/test-runs", headers=_bearer(token)).json()
    assert [r["id"] for r in listed] == [run["id"]]

    csv_resp = runs_client.get(
        f"/api/v1/test-runs/export/execucoes.csv?run_id={run['id']}", headers=_bearer(token)
    )
    assert csv_resp.status_code == 200
    lines = csv_resp.content.decode("utf-8-sig").splitlines()
    assert lines[0].startswith("rodada;rodada_id;sync_id;hostname")
    assert len(lines) == 1 + 3  # 2 execuções + 1 skipped
    assert any(";skipped;" in line for line in lines)
    assert all("Rodada 1" in line for line in lines[1:])

    tools_resp = runs_client.get(
        "/api/v1/test-runs/export/ferramentas.csv", headers=_bearer(token)
    )
    assert tools_resp.status_code == 200
    assert tools_resp.content.decode("utf-8-sig").splitlines()[0].startswith("rodada;rodada_id;sync_id")

    disk = tmp_path / "metrics" / "execucoes.csv"
    for _ in range(40):  # a cópia em disco é gravada no fim da thread
        if disk.exists() and len(disk.read_text(encoding="utf-8-sig").splitlines()) == 4:
            break
        time.sleep(0.05)
    assert len(disk.read_text(encoding="utf-8-sig").splitlines()) == 4


def test_create_run_requires_auth_and_machines(runs_client: TestClient) -> None:
    assert runs_client.post("/api/v1/test-runs", json={}).status_code == 401
    token, _ = _auth_token(runs_client, "898989")
    resp = runs_client.post(
        "/api/v1/test-runs", headers=_bearer(token), json={"name": "x", "machine_uuids": []}
    )
    assert resp.status_code == 422


def test_get_unknown_run_404(runs_client: TestClient) -> None:
    token, _ = _auth_token(runs_client, "909090")
    resp = runs_client.get(f"/api/v1/test-runs/run_{uuid4().hex[:12]}", headers=_bearer(token))
    assert resp.status_code == 404
