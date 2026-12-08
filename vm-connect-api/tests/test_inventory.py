from __future__ import annotations

from pathlib import Path
from typing import Iterator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.inventory.generator import (
    ANSIBLE_DIR,
    INVENTORY_DIR,
    INVENTORY_FILE,
    inventory_info,
    write_inventory,
)
from app.main import app

TESTS_DIR = Path(__file__).resolve().parent
TEST_DATA_DIR = TESTS_DIR / "data"


@pytest.fixture()
def inventory_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    TEST_DATA_DIR.mkdir(parents=True, exist_ok=True)
    test_db = TEST_DATA_DIR / f"test_inventory_{uuid4().hex}.db"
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
        "nome": "Inventory Tester",
        "siape": "222444",
        "senha": "SenhaForte123",
        "confirmar_senha": "SenhaForte123",
    }
    client.post("/api/v1/auth/register", json=payload)
    login = client.post(
        "/api/v1/auth/login", json={"siape": "222444", "senha": "SenhaForte123"}
    )
    return login.json()["access_token"]


def _register_body(i: int = 0) -> dict:
    return {
        "hostname": f"LAB-PC-{i + 1}",
        "ip": f"192.168.1.{100 + i}",
        "mac": f"00:1A:2B:3C:4D:{50 + i:02X}",
        "os": "Microsoft Windows 10 Pro",
        "version": "10.0.19045",
    }


def test_write_inventory_creates_yaml_file() -> None:
    from app.database import init_db

    init_db()
    ANSIBLE_DIR.mkdir(parents=True, exist_ok=True)
    INVENTORY_DIR.mkdir(parents=True, exist_ok=True)
    write_inventory()
    assert INVENTORY_FILE.exists()
    text = INVENTORY_FILE.read_text(encoding="utf-8")
    assert text.strip().startswith("all:")


def test_inventory_info_returns_host_count(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target_ansible = tmp_path / "ansible"
    target_dir = target_ansible / "inventory"
    target_dir.mkdir(parents=True, exist_ok=True)
    target_file = target_dir / "inventory.yml"
    test_db = tmp_path / "inventory_test.db"
    monkeypatch.setattr("app.database.DB_PATH", test_db)
    monkeypatch.setattr("app.inventory.generator.ANSIBLE_DIR", target_ansible)
    monkeypatch.setattr("app.inventory.generator.INVENTORY_DIR", target_dir)
    monkeypatch.setattr("app.inventory.generator.INVENTORY_FILE", target_file)

    from app.database import init_db

    init_db()
    info = inventory_info()
    assert info["host_count"] == 0
    assert "generated_at" in info


def test_inventory_refresh_endpoint_requires_auth(inventory_client: TestClient) -> None:
    assert inventory_client.post("/api/v1/bootstrap/inventory/refresh").status_code == 401
    assert inventory_client.get("/api/v1/bootstrap/inventory").status_code == 401


def test_inventory_reflects_registered_machines(inventory_client: TestClient) -> None:
    token = _auth_token(inventory_client)
    headers = {"Authorization": f"Bearer {token}"}

    for i in range(3):
        resp = inventory_client.post("/api/v1/machines/register", json=_register_body(i))
        assert resp.status_code == 201, f"register {i} falhou: {resp.text}"

    refresh = inventory_client.post(
        "/api/v1/bootstrap/inventory/refresh", headers=headers
    )
    assert refresh.status_code == 200
    refresh_data = refresh.json()
    assert refresh_data["host_count"] >= 3
    assert "generated_at" in refresh_data

    info = inventory_client.get("/api/v1/bootstrap/inventory", headers=headers)
    assert info.status_code == 200
    assert info.json()["host_count"] == refresh_data["host_count"]

    assert INVENTORY_FILE.exists()
    text = INVENTORY_FILE.read_text(encoding="utf-8")
    assert "LAB_PC_1" in text or "LAB-PC-1" in text or "host_LAB_PC_1" in text
    assert "LAB_PC_2" in text or "LAB-PC-2" in text or "host_LAB_PC_2" in text
