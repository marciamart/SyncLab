from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.machines.service import MachineService

TESTS_DIR = Path(__file__).resolve().parent
TEST_DATA_DIR = TESTS_DIR / "data"


@pytest.fixture()
def hb_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    TEST_DATA_DIR.mkdir(parents=True, exist_ok=True)
    test_db = TEST_DATA_DIR / f"test_heartbeat_{uuid4().hex}.db"
    monkeypatch.setattr("app.database.DB_PATH", test_db)
    with TestClient(app, raise_server_exceptions=True) as client:
        yield client
    if test_db.exists():
        try:
            test_db.unlink()
        except PermissionError:
            pass


def test_heartbeat_updates_last_seen_monotonically(hb_client: TestClient) -> None:
    register = hb_client.post(
        "/api/v1/machines/register",
        json={
            "hostname": "HB-PC-01",
            "ip": "10.10.0.1",
            "mac": "00:AA:BB:CC:DD:01",
            "os": "Microsoft Windows 11 Pro",
            "version": "11.0.22631",
        },
    )
    assert register.status_code == 201
    uuid = register.json()["machine_uuid"]

    def send(ip: str) -> str:
        resp = hb_client.post(
            "/api/v1/machines/heartbeat",
            json={
                "machine_uuid": uuid,
                "hostname": "HB-PC-01",
                "ip": ip,
                "mac": "00:AA:BB:CC:DD:01",
                "os": "Microsoft Windows 11 Pro",
                "version": "11.0.22631",
            },
        )
        assert resp.status_code == 200
        assert resp.json().get("status") == "online"
        status_resp = hb_client.get(f"/api/v1/machines/{uuid}/status")
        assert status_resp.status_code == 200
        last = status_resp.json()["last_seen"]
        assert last is not None
        return last

    first = send("10.10.0.2")
    second = send("10.10.0.3")
    third = send("10.10.0.4")

    def parse(iso: str) -> datetime:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt

    t1, t2, t3 = parse(first), parse(second), parse(third)
    assert t2 >= t1
    assert t3 >= t2


def test_heartbeat_unknown_machine_raises_not_found_via_service(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.schemas import MachineHeartbeatRequest
    from app.database import init_db

    test_db = tmp_path / "hb_svc.db"
    monkeypatch.setattr("app.database.DB_PATH", test_db)
    init_db()

    service = MachineService()
    payload = MachineHeartbeatRequest(
        machine_uuid="00000000-0000-0000-0000-000000000000",
        hostname="x",
        ip="127.0.0.1",
        mac="00:00:00:00:00:00",
        os="Ubuntu Linux",
        version="1",
    )
    with pytest.raises(Exception) as exc_info:
        service.heartbeat(payload)
    assert (
        "Machine" in str(exc_info.value)
        or "Maquina" in str(exc_info.value)
        or "encontrada" in str(exc_info.value)
    )
