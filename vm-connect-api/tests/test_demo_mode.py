from __future__ import annotations

import time
from pathlib import Path
from typing import Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app import demo_mode
from app.main import app

TESTS_DIR = Path(__file__).resolve().parent
TEST_DATA_DIR = TESTS_DIR / "data"


@pytest.fixture()
def demo_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    TEST_DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = TEST_DATA_DIR / f"demo_{uuid4().hex}"
    inventory_dir = tmp / "inventory"
    inventory_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("app.database.DB_PATH", tmp / "demo.db")
    monkeypatch.setattr("app.inventory.generator.ANSIBLE_DIR", tmp)
    monkeypatch.setattr("app.inventory.generator.INVENTORY_DIR", inventory_dir)
    monkeypatch.setattr("app.inventory.generator.INVENTORY_FILE", inventory_dir / "inventory.yml")
    monkeypatch.setattr("app.ansible.runner.DEFAULT_PLAYBOOKS_DIR", tmp / "playbooks")
    monkeypatch.setattr("app.ansible.runner.DEFAULT_LOGS_DIR", tmp / "logs")
    monkeypatch.setattr("app.ansible.runner.DEFAULT_INVENTORY_FILE", inventory_dir / "inventory.yml")
    monkeypatch.setenv("SYNCLAB_METRICS_DIR", str(tmp / "metrics"))
    monkeypatch.setenv("SYNCLAB_DEMO_MODE", "true")
    monkeypatch.setenv("SYNCLAB_DEMO_TASK_DELAY", "0")
    monkeypatch.setattr(demo_mode, "start_heartbeat_refresher", lambda: None)

    # O modo demo substitui estes pontos de forma global; registrá-los no
    # monkeypatch garante que voltem ao original para os outros testes.
    from app.playbook_tools import resolver_agent as ra
    from app.sync import service as sync_service

    monkeypatch.setattr(sync_service, "_default_runner_factory", sync_service._default_runner_factory)
    monkeypatch.setattr(sync_service, "_default_latency_probe", sync_service._default_latency_probe)
    monkeypatch.setattr(ra.ToolResolverAgent, "_gather", ra.ToolResolverAgent._gather)
    monkeypatch.setattr(ra, "_run_sandbox_for_candidate", ra._run_sandbox_for_candidate)

    with TestClient(app, raise_server_exceptions=True) as client:
        yield client


def _login(client: TestClient) -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"siape": demo_mode.DEMO_USER_SIAPE, "senha": demo_mode.DEMO_USER_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _wait(predicate, timeout: float = 15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.1)
    raise AssertionError("timeout")


def test_demo_seed_user_machines_tools_and_history(demo_client: TestClient) -> None:
    headers = _login(demo_client)

    machines = demo_client.get("/api/v1/machines", headers=headers).json()
    items = machines if isinstance(machines, list) else machines.get("items", machines.get("machines", []))
    assert len(items) == 4

    tools = demo_client.get("/api/v1/playbook/tools", headers=headers).json()
    tool_list = tools if isinstance(tools, list) else tools.get("items", tools.get("tools", []))
    names = {t["name"] for t in tool_list}
    assert "chocolatey" in names
    assert len(tool_list) >= 6
    assert all(t["enabled"] and not t["resolving"] for t in tool_list)

    runs = demo_client.get("/api/v1/test-runs", headers=headers).json()
    run_list = runs if isinstance(runs, list) else runs.get("items", runs.get("runs", []))
    assert len(run_list) == 1
    assert run_list[0]["completed"] == 4

    # Idempotente: rodar o seed de novo não duplica nada.
    demo_mode.seed_demo_data()
    again = demo_client.get("/api/v1/machines", headers=headers).json()
    again_items = again if isinstance(again, list) else again.get("items", again.get("machines", []))
    assert len(again_items) == 4


def test_demo_sync_completes_with_all_tools_installed(demo_client: TestClient) -> None:
    headers = _login(demo_client)
    resp = demo_client.post(
        "/api/v1/sync/start", headers=headers, json={"machine_uuid": "e9a3b5c4-7d1e-4f8b-b6d4-3d4e5f6a7b04"}
    )
    assert resp.status_code in (200, 201, 202), resp.text
    sync_uuid = resp.json()["sync_id"]

    def done():
        job = demo_client.get(f"/api/v1/sync/{sync_uuid}", headers=headers).json()
        return job if job["status"] not in ("waiting", "running") else None

    job = _wait(done)
    assert job["status"] == "completed", job
    assert job["progress"] == 100
    assert job["tool_results"]
    assert all(t["status"] == "installed" for t in job["tool_results"]), job["tool_results"]


def test_demo_resolver_resolves_unknown_tool_offline(demo_client: TestClient) -> None:
    headers = _login(demo_client)
    resp = demo_client.post(
        "/api/v1/playbook/tools/resolve", headers=headers, json={"raw_input": "Ferramenta Inventada XYZ"}
    )
    assert resp.status_code == 202, resp.text
    tool_id = resp.json()["id"]

    def resolved():
        tools = demo_client.get("/api/v1/playbook/tools", headers=headers).json()
        tool_list = tools if isinstance(tools, list) else tools.get("items", tools.get("tools", []))
        tool = next(t for t in tool_list if t["id"] == tool_id)
        return tool if not tool["resolving"] else None

    tool = _wait(resolved)
    assert tool["enabled"]
    assert tool["install_method"] == "chocolatey"
