from __future__ import annotations

from pathlib import Path
from typing import Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.bootstrap.keys import ensure_keys, SSH_DIR

TESTS_DIR = Path(__file__).resolve().parent
TEST_DATA_DIR = TESTS_DIR / "data"


@pytest.fixture()
def pk_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    TEST_DATA_DIR.mkdir(parents=True, exist_ok=True)
    test_db = TEST_DATA_DIR / f"test_bootstrap_pk_{uuid4().hex}.db"
    monkeypatch.setattr("app.database.DB_PATH", test_db)
    with TestClient(app, raise_server_exceptions=True) as client:
        yield client
    if test_db.exists():
        try:
            test_db.unlink()
        except PermissionError:
            pass


def _auth_token(client: TestClient) -> str:
    payload = {
        "nome": "PK Tester",
        "siape": "111333",
        "senha": "SenhaForte123",
        "confirmar_senha": "SenhaForte123",
    }
    client.post("/api/v1/auth/register", json=payload)
    login = client.post(
        "/api/v1/auth/login", json={"siape": "111333", "senha": "SenhaForte123"}
    )
    return login.json()["access_token"]


def test_public_key_json(pk_client: TestClient) -> None:
    response = pk_client.get("/api/v1/bootstrap/public-key")
    assert response.status_code == 200
    data = response.json()
    assert "public_key" in data
    assert "generated_at" in data
    assert data["public_key"].startswith("ssh-ed25519 ") or data["public_key"].startswith(
        "ssh-rsa "
    )


def test_public_key_text(pk_client: TestClient) -> None:
    response = pk_client.get("/api/v1/bootstrap/public-key?format=text")
    assert response.status_code == 200
    body = response.text
    assert body.startswith("ssh-ed25519 ") or body.startswith("ssh-rsa ")


def test_ensure_keys_is_idempotent() -> None:
    pair1 = ensure_keys()
    pair2 = ensure_keys()
    assert pair1.public_key == pair2.public_key
    pub_file = SSH_DIR / "synclab_ed25519.pub"
    assert pub_file.exists()


def test_download_bootstrap_script_requires_auth(pk_client: TestClient) -> None:
    unauth = pk_client.get("/api/v1/bootstrap/scripts/synclab-bootstrap.ps1")
    assert unauth.status_code == 401


def test_download_heartbeat_script_requires_auth(pk_client: TestClient) -> None:
    unauth = pk_client.get("/api/v1/bootstrap/scripts/synclab-heartbeat.ps1")
    assert unauth.status_code == 401


def test_download_bootstrap_script_with_api_base_param(pk_client: TestClient) -> None:
    token = _auth_token(pk_client)
    headers = {"Authorization": f"Bearer {token}"}
    custom_url = "https://api.synclab.example.com"
    response = pk_client.get(
        "/api/v1/bootstrap/scripts/synclab-bootstrap.ps1",
        headers=headers,
        params={"api_base_url": custom_url},
    )
    assert response.status_code == 200
    body = response.text
    assert custom_url in body
    assert "${{SYNCLAB_API_BASE_URL}}" not in body


def test_setup_script_embute_o_agente_em_base64(pk_client: TestClient) -> None:
    """O SyncLab-Setup.ps1 baixado precisa carregar o agente dentro dele.

    E o que permite que uma unica execucao do instalador deixe a maquina pronta:
    sem isso o setup nao teria o que gravar na pasta SyncLab da maquina.
    """
    import base64
    from pathlib import Path

    token = _auth_token(pk_client)
    response = pk_client.get(
        "/api/v1/bootstrap/scripts/synclab-setup.ps1",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    body = response.text
    assert "${{SYNCLAB_AGENT_B64}}" not in body, "o placeholder do agente ficou sem substituir"

    agent_path = (
        Path(__file__).resolve().parent.parent / "bootstrap-scripts" / "SyncLab-Agent.ps1"
    )
    expected = base64.b64encode(agent_path.read_bytes()).decode("ascii")
    assert expected in body

    # E o que foi embutido tem que ser o agente de verdade, decodificavel.
    decoded = base64.b64decode(expected).decode("utf-8")
    assert "SyncLab.Heartbeat" in decoded
    assert "SyncLab.Watchdog" in decoded


def test_heartbeat_endpoint_serve_o_agente(pk_client: TestClient) -> None:
    token = _auth_token(pk_client)
    response = pk_client.get(
        "/api/v1/bootstrap/scripts/synclab-heartbeat.ps1",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    assert "SyncLab-Agent.ps1" in response.headers["content-disposition"]
