from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.auth.security import utcnow
from app.database import get_connection
from app.main import app

TESTS_DIR = Path(__file__).resolve().parent
TEST_DATA_DIR = TESTS_DIR / "data"


@pytest.fixture()
def sync_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    TEST_DATA_DIR.mkdir(parents=True, exist_ok=True)
    test_db = TEST_DATA_DIR / f"test_sync_{uuid4().hex}.db"
    monkeypatch.setattr("app.database.DB_PATH", test_db)
    tmp_ansible = TEST_DATA_DIR / f"ansible_{uuid4().hex}"
    tmp_inventory_dir = tmp_ansible / "inventory"
    tmp_inventory_file = tmp_inventory_dir / "inventory.yml"
    tmp_playbooks = tmp_ansible / "playbooks"
    tmp_inventory_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("app.inventory.generator.ANSIBLE_DIR", tmp_ansible)
    monkeypatch.setattr("app.inventory.generator.INVENTORY_DIR", tmp_inventory_dir)
    monkeypatch.setattr("app.inventory.generator.INVENTORY_FILE", tmp_inventory_file)
    monkeypatch.setattr("app.ansible.runner.DEFAULT_PLAYBOOKS_DIR", tmp_playbooks)
    monkeypatch.setattr(
        "app.ansible.runner.DEFAULT_LOGS_DIR", tmp_ansible / "logs"
    )
    monkeypatch.setattr(
        "app.ansible.runner.DEFAULT_INVENTORY_FILE", tmp_inventory_file
    )

    from app.sync import service as sync_service_module

    sync_service_module._default_runner_factory = lambda: FakeRunner()
    # Sem isso cada sync tentaria abrir TCP no IP fictício e esperaria o timeout.
    monkeypatch.setattr(
        sync_service_module,
        "_default_latency_probe",
        lambda host, port: {"host": host, "port": port, "attempts": 1, "ok": 0,
                            "avg_ms": None, "min_ms": None, "max_ms": None, "error": "teste"},
    )
    with TestClient(app, raise_server_exceptions=True) as client:
        yield client
    if test_db.exists():
        try:
            test_db.unlink()
        except PermissionError:
            pass


@dataclass
class FakeResult:
    playbook: str
    inventory: str
    started_at: datetime
    finished_at: datetime | None = None
    success: bool = False
    exit_code: int | None = None
    stdout: list[str] | None = None
    stderr: list[str] | None = None
    error_message: str | None = None
    log_path: str | None = None


class FakeRunner:
    next_result: FakeResult | None = None

    def run_playbook(self, *_args: Any, on_task: Any = None, **_kwargs: Any) -> FakeResult:
        if self.next_result is not None:
            result = self.next_result
        else:
            started = utcnow()
            result = FakeResult(
                playbook="default_profile.yml",
                inventory="inventory.yml",
                started_at=started,
                finished_at=started,
                success=True,
                exit_code=0,
                stdout=[
                    "",
                    "TASK [Validar conectividade Windows via win_ping]",
                    "ok: [lab_pc_sync_01]",
                    "",
                    "TASK [Instalar Git (idempotente)]",
                    "ok: [lab_pc_sync_01]",
                    "",
                    "TASK [Instalar Java 19 (Microsoft OpenJDK)]",
                    "changed: [lab_pc_sync_01]",
                ],
                stderr=[],
                error_message=None,
                log_path="tmp/fake.log",
            )
        # Simula o streaming real do runner (app/ansible/runner.py): dispara
        # on_task assim que "vê" cada linha TASK — é o mecanismo que a UI usa
        # para o passo a passo em tempo real.
        if on_task is not None:
            for line in result.stdout or []:
                if line.startswith("TASK ["):
                    on_task(line[len("TASK [") :].rstrip("]"))
        return result


def _auth_token(client: TestClient, siape: str) -> tuple[str, int]:
    payload = {
        "nome": f"Tester Sync {siape}",
        "siape": siape,
        "senha": "SenhaForte123",
        "confirmar_senha": "SenhaForte123",
    }
    register_resp = client.post("/api/v1/auth/register", json=payload)
    user_id = register_resp.json().get("id")
    login = client.post(
        "/api/v1/auth/login", json={"siape": siape, "senha": "SenhaForte123"}
    )
    return login.json()["access_token"], int(user_id or 0)


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _seed_playbook_tools(user_id: int) -> None:
    """`start_sync` recusa (400) playbook vazio — os testes de fluxo feliz
    precisam de pelo menos a Chocolatey fixa cadastrada."""
    from app.playbook_tools.repository import PlaybookToolsRepository

    PlaybookToolsRepository().upsert_default_seed_for_user(user_id)


def _register_machine(client: TestClient, suffix: str = "01") -> str:
    body = {
        "hostname": f"LAB-PC-SYNC-{suffix}",
        "ip": f"10.0.1.{10 + int(suffix)}",
        "mac": f"AA:BB:CC:11:22:{suffix}",
        "os": "Microsoft Windows 11 Pro",
        "version": "10.0.22631",
    }
    resp = client.post("/api/v1/machines/register", json=body)
    assert resp.status_code == 201
    machine_uuid = resp.json()["machine_uuid"]
    with get_connection() as connection:
        connection.execute(
            "UPDATE machines SET last_seen = ? WHERE machine_uuid = ?",
            (utcnow().isoformat(), machine_uuid),
        )
        connection.commit()
    return machine_uuid


def test_start_sync_requires_auth_401(sync_client: TestClient) -> None:
    assert sync_client.post(
        "/api/v1/sync/start", json={"machine_uuid": str(uuid4())}
    ).status_code == 401


def test_start_sync_invalid_uuid_422(sync_client: TestClient) -> None:
    token, _ = _auth_token(sync_client, "121212")
    resp = sync_client.post(
        "/api/v1/sync/start",
        headers=_bearer(token),
        json={"machine_uuid": "not-a-uuid"},
    )
    assert resp.status_code == 422


def test_start_sync_machine_not_found_404(sync_client: TestClient) -> None:
    token, _ = _auth_token(sync_client, "232323")
    resp = sync_client.post(
        "/api/v1/sync/start",
        headers=_bearer(token),
        json={"machine_uuid": str(uuid4())},
    )
    assert resp.status_code == 404


def test_start_sync_machine_not_ready_422(sync_client: TestClient) -> None:
    token, _ = _auth_token(sync_client, "343434")
    machine_uuid = _register_machine(sync_client, "02")
    with get_connection() as connection:
        connection.execute(
            "UPDATE machines SET bootstrap_completed = 0 WHERE machine_uuid = ?",
            (machine_uuid,),
        )
        connection.commit()
    resp = sync_client.post(
        "/api/v1/sync/start",
        headers=_bearer(token),
        json={"machine_uuid": machine_uuid},
    )
    assert resp.status_code == 422


def test_start_sync_machine_offline_422(sync_client: TestClient) -> None:
    token, _ = _auth_token(sync_client, "454545")
    machine_uuid = _register_machine(sync_client, "03")
    with get_connection() as connection:
        connection.execute(
            "UPDATE machines SET last_seen = ? WHERE machine_uuid = ?",
            ("2020-01-01T00:00:00+00:00", machine_uuid),
        )
        connection.commit()
    resp = sync_client.post(
        "/api/v1/sync/start",
        headers=_bearer(token),
        json={"machine_uuid": machine_uuid},
    )
    assert resp.status_code == 422


def test_start_sync_happy_path_201_and_poll_status(
    sync_client: TestClient,
) -> None:
    token, user_id = _auth_token(sync_client, "565656")
    _seed_playbook_tools(user_id)
    machine_uuid = _register_machine(sync_client, "04")
    resp = sync_client.post(
        "/api/v1/sync/start",
        headers=_bearer(token),
        json={"machine_uuid": machine_uuid},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert "sync_id" in body
    assert body["status"] in {"waiting", "running"}

    import time

    last_body: dict[str, Any] = {}
    for _ in range(50):
        status = sync_client.get(
            f"/api/v1/sync/{body['sync_id']}", headers=_bearer(token)
        )
        assert status.status_code == 200
        last_body = status.json()
        if last_body["status"] in {"completed", "failed"}:
            break
        time.sleep(0.05)
    assert last_body["status"] == "completed"
    assert last_body["progress"] == 100
    assert last_body["machine_uuid"] == machine_uuid
    assert last_body["started_at"] is not None
    assert last_body["finished_at"] is not None
    assert isinstance(last_body["execution_time"], int)
    # Sem SYNCLAB_EVAL_MODE a resposta não expõe métricas internas.
    assert last_body.get("metrics") is None


def _run_sync_and_wait(client: TestClient, token: str, machine_uuid: str) -> dict[str, Any]:
    import time

    resp = client.post("/api/v1/sync/start", headers=_bearer(token), json={"machine_uuid": machine_uuid})
    assert resp.status_code == 201
    sync_id = resp.json()["sync_id"]
    body: dict[str, Any] = {}
    for _ in range(50):
        body = client.get(f"/api/v1/sync/{sync_id}", headers=_bearer(token)).json()
        if body["status"] in {"completed", "completed_with_errors", "failed"}:
            break
        time.sleep(0.05)
    return body


def test_eval_mode_exposes_playbook_generation_time(
    sync_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SYNCLAB_EVAL_MODE", "true")
    token, user_id = _auth_token(sync_client, "575757")
    _seed_playbook_tools(user_id)
    machine_uuid = _register_machine(sync_client, "07")
    body = _run_sync_and_wait(sync_client, token, machine_uuid)
    assert body["status"] == "completed"
    metrics = body["metrics"]
    assert isinstance(metrics, dict)
    assert metrics["playbook_generation_s"] >= 0
    assert "tools_enabled" in metrics


def test_start_sync_prevents_duplicate_409(sync_client: TestClient) -> None:
    token, user_id = _auth_token(sync_client, "676767")
    _seed_playbook_tools(user_id)
    machine_uuid = _register_machine(sync_client, "05")

    class SlowRunner:
        def run_playbook(self, *_args: Any, **_kwargs: Any) -> FakeResult:
            import time

            time.sleep(0.2)
            started = utcnow()
            return FakeResult(
                playbook="default_profile.yml",
                inventory="inventory.yml",
                started_at=started,
                finished_at=utcnow(),
                success=True,
                exit_code=0,
                stdout=[],
                stderr=[],
                log_path=None,
            )

    from app.sync import service as sync_service_module

    sync_service_module._default_runner_factory = lambda: SlowRunner()

    resp_a = sync_client.post(
        "/api/v1/sync/start",
        headers=_bearer(token),
        json={"machine_uuid": machine_uuid},
    )
    assert resp_a.status_code == 201
    resp_b = sync_client.post(
        "/api/v1/sync/start",
        headers=_bearer(token),
        json={"machine_uuid": machine_uuid},
    )
    assert resp_b.status_code == 409


def test_sync_status_requires_auth_401(sync_client: TestClient) -> None:
    assert sync_client.get(f"/api/v1/sync/{uuid4()}").status_code == 401


def test_sync_status_not_found_404(sync_client: TestClient) -> None:
    token, _ = _auth_token(sync_client, "787878")
    resp = sync_client.get(
        f"/api/v1/sync/sync_{uuid4().hex}", headers=_bearer(token)
    )
    assert resp.status_code == 404


def test_sync_inventory_update_requires_auth_401(sync_client: TestClient) -> None:
    assert sync_client.post("/api/v1/sync/inventory/update").status_code == 401


def test_sync_status_reflects_partial_tool_failure(sync_client: TestClient) -> None:
    """O caso que motivou tool_results: Ansible retorna exit_code=0 (todo task
    tem ignore_errors+failed_when:false), mas a Validação final mostra que uma
    ferramenta NÃO foi instalada. A API precisa refletir isso como
    'completed_with_errors' com o detalhe por ferramenta — não como sucesso
    genérico."""
    token, user_id = _auth_token(sync_client, "909090")
    _seed_playbook_tools(user_id)
    machine_uuid = _register_machine(sync_client, "07")

    from app.sync import service as sync_service_module

    class ValidationFakeRunner:
        def run_playbook(self, *_a: Any, on_task: Any = None, **_kw: Any) -> FakeResult:
            started = utcnow()
            stdout = [
                "TASK [03. Instalar Chocolatey (gerenciador de pacotes)] ****",
                'skipping: [h] => {"changed": false, "msg": "skipped, since C:\\\\ProgramData\\\\chocolatey\\\\bin\\\\choco.exe exists"}',
                "TASK [Extrair ZIP: Java 19 (OpenJDK HotSpot) -> C:\\Java\\jdk-19.0.2] ****",
                'changed: [h] => {"changed": true, "stdout": "zip_extract_openjdk19_err=boom", "stdout_lines": ["zip_extract_openjdk19_err=boom"]}',
                "TASK [Validação final - softwares instalados (caminhos completos, sem PATH)] ****",
                'changed: [h] => {"changed": true, "stdout_lines": ["[Chocolatey] 2.2.2", "[Java 19 (OpenJDK HotSpot)] NAO ENCONTRADO"]}',
            ]
            if on_task is not None:
                for line in stdout:
                    if line.startswith("TASK ["):
                        on_task(line[len("TASK [") :].split("] ")[0])
            return FakeResult(
                playbook="x.yml",
                inventory="inventory.yml",
                started_at=started,
                finished_at=started,
                success=True,
                exit_code=0,
                stdout=stdout,
                stderr=[],
                log_path=None,
            )

    sync_service_module._default_runner_factory = lambda: ValidationFakeRunner()

    resp = sync_client.post(
        "/api/v1/sync/start",
        headers=_bearer(token),
        json={"machine_uuid": machine_uuid},
    )
    assert resp.status_code == 201
    sync_id = resp.json()["sync_id"]

    import time

    last_body: dict[str, Any] = {}
    for _ in range(50):
        status = sync_client.get(f"/api/v1/sync/{sync_id}", headers=_bearer(token))
        assert status.status_code == 200
        last_body = status.json()
        if last_body["status"] in {"completed", "completed_with_errors", "failed"}:
            break
        time.sleep(0.05)

    assert last_body["status"] == "completed_with_errors", last_body
    assert last_body["tool_results"] is not None
    by_name = {t["name"]: t for t in last_body["tool_results"]}
    assert by_name["chocolatey"]["status"] == "already_installed"
    assert by_name["openjdk19"]["status"] == "failed"
    assert by_name["openjdk19"]["message"]


def test_sync_inventory_update_authenticated_200(sync_client: TestClient) -> None:
    token, _ = _auth_token(sync_client, "898989")
    _register_machine(sync_client, "06")
    resp = sync_client.post(
        "/api/v1/sync/inventory/update", headers=_bearer(token)
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "host_count" in data
    assert data["host_count"] >= 1
    assert "path" in data
