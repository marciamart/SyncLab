from __future__ import annotations

from pathlib import Path
from typing import Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.bootstrap.sessions import OnboardingSessionService
from app.database import get_connection
from app.main import app

TESTS_DIR = Path(__file__).resolve().parent
TEST_DATA_DIR = TESTS_DIR / "data"


@pytest.fixture()
def sessions_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    TEST_DATA_DIR.mkdir(parents=True, exist_ok=True)
    test_db = TEST_DATA_DIR / f"test_onboarding_sessions_{uuid4().hex}.db"
    monkeypatch.setattr("app.database.DB_PATH", test_db)
    with TestClient(app, raise_server_exceptions=True) as client:
        yield client
    if test_db.exists():
        try:
            test_db.unlink()
        except PermissionError:
            pass


def _auth_token(client: TestClient, siape: str) -> tuple[str, int]:
    payload = {
        "nome": f"Tester {siape}",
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


def _register_machine(client: TestClient) -> str:
    body = {
        "hostname": "LAB-PC-SESSION-01",
        "ip": "10.0.0.22",
        "mac": "AA:BB:CC:11:22:33",
        "os": "Microsoft Windows 11 Pro",
        "version": "10.0.22631",
    }
    resp = client.post("/api/v1/machines/register", json=body)
    assert resp.status_code == 201
    return resp.json()["machine_uuid"]


def test_create_session_as_authenticated_user_201(
    sessions_client: TestClient,
) -> None:
    token, _ = _auth_token(sessions_client, siape="111111")
    resp = sessions_client.post(
        "/api/v1/bootstrap/onboarding-sessions", headers=_bearer(token)
    )
    assert resp.status_code == 201
    data = resp.json()
    assert "session_id" in data
    assert "expires_at" in data
    assert data["expires_at"] is not None


def test_create_session_requires_auth_401(sessions_client: TestClient) -> None:
    resp = sessions_client.post("/api/v1/bootstrap/onboarding-sessions")
    assert resp.status_code == 401


def test_create_session_custom_ttl(sessions_client: TestClient) -> None:
    token, _ = _auth_token(sessions_client, siape="222222")
    resp_1 = sessions_client.post(
        "/api/v1/bootstrap/onboarding-sessions?ttl_minutes=1",
        headers=_bearer(token),
    )
    assert resp_1.status_code == 201

    resp_2 = sessions_client.post(
        "/api/v1/bootstrap/onboarding-sessions?ttl_minutes=120",
        headers=_bearer(token),
    )
    assert resp_2.status_code == 201

    resp_low = sessions_client.post(
        "/api/v1/bootstrap/onboarding-sessions?ttl_minutes=0",
        headers=_bearer(token),
    )
    assert resp_low.status_code == 422

    resp_high = sessions_client.post(
        "/api/v1/bootstrap/onboarding-sessions?ttl_minutes=121",
        headers=_bearer(token),
    )
    assert resp_high.status_code == 422


def test_get_session_status_pending_200(sessions_client: TestClient) -> None:
    token, _ = _auth_token(sessions_client, siape="333333")
    create_resp = sessions_client.post(
        "/api/v1/bootstrap/onboarding-sessions", headers=_bearer(token)
    )
    session_id = create_resp.json()["session_id"]

    status_resp = sessions_client.get(
        f"/api/v1/bootstrap/onboarding-sessions/{session_id}", headers=_bearer(token)
    )
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["session_id"] == session_id
    assert status_data["status"] == "pending"
    assert status_data["machine_uuid"] is None
    assert status_data["completed_at"] is None


def test_get_session_enforces_ownership_404(sessions_client: TestClient) -> None:
    token_a, _ = _auth_token(sessions_client, siape="444444")
    token_b, _ = _auth_token(sessions_client, siape="555555")

    session_a = sessions_client.post(
        "/api/v1/bootstrap/onboarding-sessions", headers=_bearer(token_a)
    ).json()["session_id"]

    other_user_get = sessions_client.get(
        f"/api/v1/bootstrap/onboarding-sessions/{session_a}",
        headers=_bearer(token_b),
    )
    assert other_user_get.status_code == 404


def test_get_session_not_found_404(sessions_client: TestClient) -> None:
    token, _ = _auth_token(sessions_client, siape="666666")
    resp = sessions_client.get(
        "/api/v1/bootstrap/onboarding-sessions/00000000-0000-0000-0000-000000000000",
        headers=_bearer(token),
    )
    assert resp.status_code == 404


def test_complete_session_success_returns_completed(
    sessions_client: TestClient,
) -> None:
    token, user_id = _auth_token(sessions_client, siape="777777")
    conn = get_connection()
    try:
        service = OnboardingSessionService()
        # Vamos consultar o token da sessão via service porque ele não é exposto no endpoint de create
        raw_session = service.repository.create_session(
            created_by_user_id=user_id, ttl_minutes=30
        )
    finally:
        conn.close()

    session_id = raw_session["session_id"]
    session_token = raw_session["session_token"]
    machine_uuid = _register_machine(sessions_client)

    complete_resp = sessions_client.post(
        f"/api/v1/bootstrap/onboarding-sessions/{session_id}/complete",
        json={
            "session_token": session_token,
            "machine_uuid": machine_uuid,
        },
    )
    assert complete_resp.status_code == 200, complete_resp.text
    complete_data = complete_resp.json()
    assert complete_data["status"] == "completed"
    assert complete_data["machine_uuid"] == machine_uuid
    assert complete_data["completed_at"] is not None

    status_resp = sessions_client.get(
        f"/api/v1/bootstrap/onboarding-sessions/{session_id}", headers=_bearer(token)
    )
    assert status_resp.status_code == 200
    assert status_resp.json()["machine_uuid"] == machine_uuid


def test_complete_session_public_no_auth_required(sessions_client: TestClient) -> None:
    _, user_id = _auth_token(sessions_client, siape="888888")
    conn = get_connection()
    try:
        service = OnboardingSessionService()
        raw_session = service.repository.create_session(
            created_by_user_id=user_id, ttl_minutes=30
        )
    finally:
        conn.close()

    machine_uuid = _register_machine(sessions_client)
    complete_resp = sessions_client.post(
        f"/api/v1/bootstrap/onboarding-sessions/{raw_session['session_id']}/complete",
        json={
            "session_token": raw_session["session_token"],
            "machine_uuid": machine_uuid,
        },
    )
    assert complete_resp.status_code == 200


def test_complete_session_wrong_token_401(sessions_client: TestClient) -> None:
    _, user_id = _auth_token(sessions_client, siape="999999")
    conn = get_connection()
    try:
        service = OnboardingSessionService()
        raw_session = service.repository.create_session(
            created_by_user_id=user_id, ttl_minutes=30
        )
    finally:
        conn.close()

    machine_uuid = _register_machine(sessions_client)
    complete_resp = sessions_client.post(
        f"/api/v1/bootstrap/onboarding-sessions/{raw_session['session_id']}/complete",
        json={
            "session_token": "WRONG-TOKEN-12345",
            "machine_uuid": machine_uuid,
        },
    )
    assert complete_resp.status_code == 401


def test_complete_session_not_found_404(sessions_client: TestClient) -> None:
    machine_uuid = _register_machine(sessions_client)
    resp = sessions_client.post(
        "/api/v1/bootstrap/onboarding-sessions/00000000-0000-0000-0000-000000000000/complete",
        json={
            "session_token": "VALID_LENGTH_TOKEN_12345678901234567890",
            "machine_uuid": machine_uuid,
        },
    )
    assert resp.status_code == 404


def test_complete_session_already_completed_409(sessions_client: TestClient) -> None:
    _, user_id = _auth_token(sessions_client, siape="101010")
    conn = get_connection()
    try:
        service = OnboardingSessionService()
        raw_session = service.repository.create_session(
            created_by_user_id=user_id, ttl_minutes=30
        )
    finally:
        conn.close()

    machine_uuid = _register_machine(sessions_client)
    url = f"/api/v1/bootstrap/onboarding-sessions/{raw_session['session_id']}/complete"
    payload = {
        "session_token": raw_session["session_token"],
        "machine_uuid": machine_uuid,
    }
    first = sessions_client.post(url, json=payload)
    assert first.status_code == 200

    second = sessions_client.post(url, json=payload)
    assert second.status_code == 409


def test_complete_session_expired_410(
    sessions_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, user_id = _auth_token(sessions_client, siape="121212")
    conn = get_connection()
    try:
        service = OnboardingSessionService()
        raw_session = service.repository.create_session(
            created_by_user_id=user_id, ttl_minutes=1
        )
        # Força expiração atualizando expires_at para 2h atrás no banco
        from datetime import datetime, timedelta, timezone
        past = (
            datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=2)
        ).isoformat(timespec="seconds")
        with service.repository._conn:
            service.repository._conn.execute(
                "UPDATE onboarding_sessions SET expires_at = ? WHERE id = ?",
                (past, int(raw_session["id"])),
            )
    finally:
        conn.close()

    machine_uuid = _register_machine(sessions_client)
    complete_resp = sessions_client.post(
        f"/api/v1/bootstrap/onboarding-sessions/{raw_session['session_id']}/complete",
        json={
            "session_token": raw_session["session_token"],
            "machine_uuid": machine_uuid,
        },
    )
    assert complete_resp.status_code == 410


def test_complete_session_invalid_machine_uuid_422(sessions_client: TestClient) -> None:
    _, user_id = _auth_token(sessions_client, siape="131313")
    conn = get_connection()
    try:
        service = OnboardingSessionService()
        raw_session = service.repository.create_session(
            created_by_user_id=user_id, ttl_minutes=30
        )
    finally:
        conn.close()

    resp = sessions_client.post(
        f"/api/v1/bootstrap/onboarding-sessions/{raw_session['session_id']}/complete",
        json={
            "session_token": raw_session["session_token"],
            "machine_uuid": "not-a-uuid",
        },
    )
    assert resp.status_code == 422


def test_download_setup_requires_auth_401(sessions_client: TestClient) -> None:
    resp = sessions_client.get("/api/v1/bootstrap/scripts/synclab-setup.ps1")
    assert resp.status_code == 401


def test_download_setup_no_session_returns_content_200(
    sessions_client: TestClient,
) -> None:
    token, _ = _auth_token(sessions_client, siape="141414")
    resp = sessions_client.get(
        "/api/v1/bootstrap/scripts/synclab-setup.ps1",
        headers=_bearer(token),
    )
    assert resp.status_code == 200
    disposition = resp.headers.get("Content-Disposition", "")
    assert "SyncLab-Setup.ps1" in disposition
    assert len(resp.content) > 0


def test_download_setup_with_valid_session_interpolates_token(
    sessions_client: TestClient,
) -> None:
    token, user_id = _auth_token(sessions_client, siape="151515")
    conn = get_connection()
    try:
        service = OnboardingSessionService()
        raw_session = service.repository.create_session(
            created_by_user_id=user_id, ttl_minutes=30
        )
    finally:
        conn.close()

    api_base = "http://192.168.1.50:8000"
    resp = sessions_client.get(
        "/api/v1/bootstrap/scripts/synclab-setup.ps1",
        headers=_bearer(token),
        params={
            "api_base_url": api_base,
            "session_id": raw_session["session_id"],
        },
    )
    assert resp.status_code == 200, resp.text
    content = resp.content.decode("utf-8")
    assert "${{SYNCLAB_API_BASE_URL}}" not in content
    assert "${{SYNCLAB_ONBOARDING_SESSION_ID}}" not in content
    assert "${{SYNCLAB_ONBOARDING_SESSION_TOKEN}}" not in content
    assert raw_session["session_id"] in content
    assert raw_session["session_token"] in content
    assert api_base in content


def test_download_setup_session_not_found_404(sessions_client: TestClient) -> None:
    token, _ = _auth_token(sessions_client, siape="161616")
    resp = sessions_client.get(
        "/api/v1/bootstrap/scripts/synclab-setup.ps1",
        headers=_bearer(token),
        params={"session_id": "00000000-0000-0000-0000-000000000000"},
    )
    assert resp.status_code == 404


def test_download_setup_session_completed_409(sessions_client: TestClient) -> None:
    token, user_id = _auth_token(sessions_client, siape="171717")
    conn = get_connection()
    try:
        service = OnboardingSessionService()
        raw_session = service.repository.create_session(
            created_by_user_id=user_id, ttl_minutes=30
        )
        machine_uuid = _register_machine(sessions_client)
        service.complete(
            session_id=raw_session["session_id"],
            session_token=raw_session["session_token"],
            machine_uuid=machine_uuid,
        )
    finally:
        conn.close()

    resp = sessions_client.get(
        "/api/v1/bootstrap/scripts/synclab-setup.ps1",
        headers=_bearer(token),
        params={"session_id": raw_session["session_id"]},
    )
    assert resp.status_code == 409


def test_download_setup_session_other_user_404(sessions_client: TestClient) -> None:
    token_a, user_id_a = _auth_token(sessions_client, siape="181818")
    token_b, _ = _auth_token(sessions_client, siape="191919")
    conn = get_connection()
    try:
        service = OnboardingSessionService()
        raw_session = service.repository.create_session(
            created_by_user_id=user_id_a, ttl_minutes=30
        )
    finally:
        conn.close()

    resp = sessions_client.get(
        "/api/v1/bootstrap/scripts/synclab-setup.ps1",
        headers=_bearer(token_b),
        params={"session_id": raw_session["session_id"]},
    )
    assert resp.status_code == 404
