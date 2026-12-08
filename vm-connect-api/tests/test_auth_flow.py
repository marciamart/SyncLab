from __future__ import annotations

from pathlib import Path
from typing import Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app

TESTS_DIR = Path(__file__).resolve().parent
TEST_DATA_DIR = TESTS_DIR / "data"


@pytest.fixture()
def api_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    TEST_DATA_DIR.mkdir(parents=True, exist_ok=True)
    test_db_path = TEST_DATA_DIR / f"test_integration_app_{uuid4().hex}.db"

    monkeypatch.setattr("app.database.DB_PATH", test_db_path)

    with TestClient(app, raise_server_exceptions=True) as client:
        yield client

    if test_db_path.exists():
        try:
            test_db_path.unlink()
        except PermissionError:
            pass


def _payload_register(siape: str = "123456", senha: str = "SenhaForte123") -> dict[str, str]:
    return {
        "nome": "Administrador Silva",
        "siape": siape,
        "senha": senha,
        "confirmar_senha": senha,
    }


def test_register_creates_user(api_client: TestClient) -> None:
    payload = _payload_register(siape="101010")
    response = api_client.post("/api/v1/auth/register", json=payload)

    assert response.status_code == 201
    data = response.json()
    assert data["siape"] == "101010"
    assert "id" in data
    assert "password_hash" not in data


def test_register_rejects_duplicate_siape(api_client: TestClient) -> None:
    payload = _payload_register(siape="202020")
    first = api_client.post("/api/v1/auth/register", json=payload)
    assert first.status_code == 201

    second = api_client.post("/api/v1/auth/register", json=payload)
    assert second.status_code == 409
    detail = second.json()["detail"]
    assert "SIAPE" in detail


def test_login_and_me_flow(api_client: TestClient) -> None:
    siape = "303030"
    senha = "SenhaForte123"
    api_client.post("/api/v1/auth/register", json=_payload_register(siape=siape, senha=senha))

    login_response = api_client.post(
        "/api/v1/auth/login", json={"siape": siape, "senha": senha}
    )
    assert login_response.status_code == 200
    login_data = login_response.json()
    assert "access_token" in login_data
    token = login_data["access_token"]

    me_response = api_client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
    )
    assert me_response.status_code == 200
    me_data = me_response.json()
    assert me_data["siape"] == siape


def test_login_returns_same_message_for_invalid_siape_or_password(
    api_client: TestClient,
) -> None:
    siape = "404040"
    senha = "SenhaForte123"
    api_client.post("/api/v1/auth/register", json=_payload_register(siape=siape, senha=senha))

    wrong_siape = api_client.post(
        "/api/v1/auth/login", json={"siape": "999999", "senha": senha}
    )
    wrong_senha = api_client.post(
        "/api/v1/auth/login", json={"siape": siape, "senha": "SenhaErrada1"}
    )

    assert wrong_siape.status_code == 401
    assert wrong_senha.status_code == 401
    assert wrong_siape.json()["detail"] == wrong_senha.json()["detail"]


def test_logout_invalidates_session(api_client: TestClient) -> None:
    siape = "505050"
    senha = "SenhaForte123"
    api_client.post("/api/v1/auth/register", json=_payload_register(siape=siape, senha=senha))

    login_response = api_client.post(
        "/api/v1/auth/login", json={"siape": siape, "senha": senha}
    )
    assert login_response.status_code == 200
    token = login_response.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    logout_response = api_client.post("/api/v1/auth/logout", headers=headers)
    assert logout_response.status_code == 200

    me_after_logout = api_client.get("/api/v1/auth/me", headers=headers)
    assert me_after_logout.status_code == 401
