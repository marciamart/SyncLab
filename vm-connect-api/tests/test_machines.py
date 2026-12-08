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
def machines_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    TEST_DATA_DIR.mkdir(parents=True, exist_ok=True)
    test_db = TEST_DATA_DIR / f"test_machines_{uuid4().hex}.db"
    monkeypatch.setattr("app.database.DB_PATH", test_db)
    with TestClient(app, raise_server_exceptions=True) as client:
        yield client
    if test_db.exists():
        try:
            test_db.unlink()
        except PermissionError:
            pass


def _auth_token(client: TestClient, siape: str = "987654") -> str:
    payload = {
        "nome": "Maquinas Tester",
        "siape": siape,
        "senha": "SenhaForte123",
        "confirmar_senha": "SenhaForte123",
    }
    client.post("/api/v1/auth/register", json=payload)
    login = client.post(
        "/api/v1/auth/login", json={"siape": siape, "senha": "SenhaForte123"}
    )
    return login.json()["access_token"]


def _register_body() -> dict:
    return {
        "hostname": "LAB-PC-01",
        "ip": "192.168.56.101",
        "mac": "00:1A:2B:3C:4D:5E",
        "os": "Microsoft Windows 10 Pro",
        "version": "10.0.19045",
    }


def test_register_machine_creates_record(machines_client: TestClient) -> None:
    body = _register_body()
    response = machines_client.post("/api/v1/machines/register", json=body)
    assert response.status_code == 201, f"resposta: {response.status_code} {response.text}"
    data = response.json()
    assert "machine_uuid" in data


def test_register_rejects_invalid_mac_or_ip(machines_client: TestClient) -> None:
    body = _register_body()
    body["mac"] = "00:1A:2B:3C:4D"
    bad_mac = machines_client.post("/api/v1/machines/register", json=body)
    assert bad_mac.status_code == 422

    body2 = _register_body()
    body2["ip"] = "999.999.999.999"
    bad_ip = machines_client.post("/api/v1/machines/register", json=body2)
    assert bad_ip.status_code == 422


def test_heartbeat_updates_last_seen_and_fields(machines_client: TestClient) -> None:
    register = machines_client.post("/api/v1/machines/register", json=_register_body())
    assert register.status_code == 201
    uuid = register.json()["machine_uuid"]

    token = _auth_token(machines_client, siape="666666")
    headers = {"Authorization": f"Bearer {token}"}

    hb_payload = {
        "machine_uuid": uuid,
        "hostname": "LAB-PC-01",
        "ip": "192.168.56.150",
        "mac": "00:1A:2B:3C:4D:5E",
        "os": "Microsoft Windows 10 Pro",
        "version": "10.0.19045",
    }
    hb = machines_client.post("/api/v1/machines/heartbeat", json=hb_payload)
    assert hb.status_code == 200
    hb_data = hb.json()
    assert hb_data.get("status") == "online"

    detail = machines_client.get(f"/api/v1/machines/{uuid}", headers=headers)
    assert detail.status_code == 200
    detail_data = detail.json()
    assert detail_data["ip"] == "192.168.56.150"
    assert detail_data["last_seen"] is not None


def test_heartbeat_returns_404_for_unknown_uuid(machines_client: TestClient) -> None:
    fake = "6ba7b810-9dad-11d1-80b4-00c04fd430c8"
    hb_payload = {
        "machine_uuid": fake,
        "hostname": "LAB-PC-99",
        "ip": "10.0.0.1",
        "mac": "00:00:00:00:00:00",
        "os": "Ubuntu Linux",
        "version": "22.04",
    }
    hb = machines_client.post("/api/v1/machines/heartbeat", json=hb_payload)
    assert hb.status_code == 404
    detail = hb.json()["detail"]
    assert "Maquina" in detail or "encontrada" in detail


def test_machine_status_returns_registered_false_for_unknown_uuid(
    machines_client: TestClient,
) -> None:
    fake = "6ba7b810-9dad-11d1-80b4-00c04fd430c9"
    response = machines_client.get(f"/api/v1/machines/{fake}/status")
    assert response.status_code == 200
    data = response.json()
    assert data["registered"] is False
    assert data["ansible_ready"] is False
    assert data["last_seen"] is None


def test_machine_status_returns_registered_true_after_register(
    machines_client: TestClient,
) -> None:
    register = machines_client.post("/api/v1/machines/register", json=_register_body())
    assert register.status_code == 201
    uuid = register.json()["machine_uuid"]
    status = machines_client.get(f"/api/v1/machines/{uuid}/status")
    assert status.status_code == 200
    data = status.json()
    assert data["registered"] is True
    assert data["ansible_ready"] is True


def test_list_and_detail_require_authentication(machines_client: TestClient) -> None:
    register = machines_client.post("/api/v1/machines/register", json=_register_body())
    assert register.status_code == 201
    uuid = register.json()["machine_uuid"]

    assert machines_client.get("/api/v1/machines").status_code == 401
    assert machines_client.get(f"/api/v1/machines/{uuid}").status_code == 401


def test_list_and_detail_return_registered_data(machines_client: TestClient) -> None:
    token = _auth_token(machines_client, siape="111222")
    headers = {"Authorization": f"Bearer {token}"}

    register = machines_client.post("/api/v1/machines/register", json=_register_body())
    assert register.status_code == 201
    uuid_created = register.json()["machine_uuid"]

    list_response = machines_client.get("/api/v1/machines", headers=headers)
    assert list_response.status_code == 200
    data = list_response.json()
    assert len(data) >= 1

    first = next((m for m in data if m["machine_uuid"] == uuid_created), None)
    assert first is not None

    detail = machines_client.get(f"/api/v1/machines/{first['machine_uuid']}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["machine_uuid"] == first["machine_uuid"]
    assert detail.json()["mac_address"] is not None
    assert detail.json()["operating_system"] is not None


# -----------------------------------------------------------------------------
# Limiar de offline configuravel e auto-recuperacao do agente
# -----------------------------------------------------------------------------


def test_is_online_respeita_limiar_configurado(
    machines_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import timedelta

    from app.auth.security import utcnow
    from app.machines.repository import MachineRepository

    register = machines_client.post("/api/v1/machines/register", json=_register_body())
    uuid = register.json()["machine_uuid"]
    token = _auth_token(machines_client, siape="111222")
    headers = {"Authorization": f"Bearer {token}"}

    monkeypatch.setenv("SYNCLAB_HEARTBEAT_OFFLINE_MINUTES", "15")

    def _set_last_seen(minutes_ago: int) -> None:
        MachineRepository().update_heartbeat(
            machine_uuid=uuid,
            hostname="LAB-PC-01",
            ip="192.168.56.101",
            mac_address="00:1A:2B:3C:4D:5E",
            operating_system="Microsoft Windows 10 Pro",
            os_version="10.0.19045",
            heartbeat_ts=utcnow() - timedelta(minutes=minutes_ago),
        )

    def _is_online() -> bool:
        detail = machines_client.get(f"/api/v1/machines/{uuid}", headers=headers)
        assert detail.status_code == 200
        return detail.json()["is_online"]

    _set_last_seen(5)
    assert _is_online() is True, "5 min atras esta dentro do limiar de 15"

    _set_last_seen(20)
    assert _is_online() is False, "20 min atras ultrapassa o limiar de 15"

    # O mesmo last_seen de 20 min passa a contar como online com limiar maior:
    # prova que a variavel de ambiente e realmente lida, e nao um valor fixo.
    monkeypatch.setenv("SYNCLAB_HEARTBEAT_OFFLINE_MINUTES", "60")
    assert _is_online() is True


def test_limiar_invalido_cai_no_padrao(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.machines.service import (
        DEFAULT_HEARTBEAT_OFFLINE_MINUTES,
        heartbeat_offline_minutes,
    )

    monkeypatch.delenv("SYNCLAB_HEARTBEAT_OFFLINE_MINUTES", raising=False)
    assert heartbeat_offline_minutes() == DEFAULT_HEARTBEAT_OFFLINE_MINUTES

    for invalido in ("abc", "0", "-5", ""):
        monkeypatch.setenv("SYNCLAB_HEARTBEAT_OFFLINE_MINUTES", invalido)
        assert heartbeat_offline_minutes() == DEFAULT_HEARTBEAT_OFFLINE_MINUTES

    monkeypatch.setenv("SYNCLAB_HEARTBEAT_OFFLINE_MINUTES", "30")
    assert heartbeat_offline_minutes() == 30


def test_reregistro_com_uuid_conhecido_nao_duplica(machines_client: TestClient) -> None:
    """Caminho de auto-recuperacao do agente quando o heartbeat responde 404.

    O agente reenvia /machines/register com o machine_uuid que ja tem salvo em
    machine.json. Precisa restaurar o registro sem criar uma segunda maquina.
    """
    register = machines_client.post("/api/v1/machines/register", json=_register_body())
    uuid = register.json()["machine_uuid"]

    token = _auth_token(machines_client, siape="333444")
    headers = {"Authorization": f"Bearer {token}"}
    antes = machines_client.get("/api/v1/machines", headers=headers).json()
    assert len(antes) == 1

    body = _register_body()
    body["machine_uuid"] = uuid
    body["ip"] = "192.168.56.200"
    reregister = machines_client.post("/api/v1/machines/register", json=body)
    assert reregister.status_code == 201
    assert reregister.json()["machine_uuid"] == uuid

    depois = machines_client.get("/api/v1/machines", headers=headers).json()
    assert len(depois) == 1, "o re-registro nao pode criar uma maquina duplicada"
    assert depois[0]["ip"] == "192.168.56.200"

    # E o heartbeat volta a funcionar com o mesmo UUID.
    hb = machines_client.post(
        "/api/v1/machines/heartbeat",
        json={
            "machine_uuid": uuid,
            "hostname": "LAB-PC-01",
            "ip": "192.168.56.200",
            "mac": "00:1A:2B:3C:4D:5E",
            "os": "Microsoft Windows 10 Pro",
            "version": "10.0.19045",
        },
    )
    assert hb.status_code == 200
