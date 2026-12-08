from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app

TESTS_DIR = Path(__file__).resolve().parent
TEST_DATA_DIR = TESTS_DIR / "data"


@pytest.fixture()
def cors_client(monkeypatch: pytest.MonkeyPatch):
    TEST_DATA_DIR.mkdir(parents=True, exist_ok=True)
    db = TEST_DATA_DIR / f"cors_check_{uuid4().hex}.db"
    monkeypatch.setattr("app.database.DB_PATH", db)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client
    if db.exists():
        try:
            db.unlink()
        except PermissionError:
            pass


def test_options_preflight_register(cors_client: TestClient) -> None:
    response = cors_client.options(
        "/api/v1/auth/register",
        headers={
            "Origin": "http://127.0.0.1:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    print("PREFLIGHT register status:", response.status_code)
    print("PREFLIGHT register headers:", dict(response.headers))
    print("PREFLIGHT register body:", response.text[:200])
    assert 200 <= response.status_code < 300, f"esperava 20x, recebeu {response.status_code}"
    assert "access-control-allow-origin" in {k.lower() for k in response.headers}


def test_options_preflight_login(cors_client: TestClient) -> None:
    response = cors_client.options(
        "/api/v1/auth/login",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,authorization",
        },
    )
    print("PREFLIGHT login status:", response.status_code)
    print("PREFLIGHT login headers:", dict(response.headers))
    assert 200 <= response.status_code < 300


def test_register_actual_post_with_origin(cors_client: TestClient) -> None:
    payload = {
        "nome": "Cors Tester",
        "siape": "777888",
        "senha": "SenhaForte123",
        "confirmar_senha": "SenhaForte123",
    }
    response = cors_client.post(
        "/api/v1/auth/register",
        json=payload,
        headers={"Origin": "http://localhost:5173"},
    )
    print("REGISTER status:", response.status_code)
    print("REGISTER headers:", dict(response.headers))
    print("REGISTER body:", response.text[:300])
    assert 200 <= response.status_code < 300
    assert "access-control-allow-origin" in {k.lower() for k in response.headers}
