"""Cliente mínimo da API REST do SyncLab, usado pelos scripts de avaliação
(simula o uso real do painel)."""
from __future__ import annotations

import os
import time
from typing import Any, Optional

import httpx


class SyncLabAPI:
    def __init__(self, base_url: str, *, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self._client = httpx.Client(base_url=self.base_url, timeout=timeout)
        self._token: Optional[str] = None
        self._token_at = 0.0

    # ------------------------------------------------------------- auth
    def login(self, siape: Optional[str] = None, senha: Optional[str] = None) -> None:
        siape = siape or os.getenv("EVAL_API_USER") or os.getenv("SYNCLAB_DEFAULT_ADMIN_SIAPE") or "admin"
        senha = senha or os.getenv("EVAL_API_PASSWORD") or os.getenv("SYNCLAB_DEFAULT_ADMIN_PASSWORD")
        if not senha:
            raise RuntimeError(
                "Defina EVAL_API_PASSWORD (ou SYNCLAB_DEFAULT_ADMIN_PASSWORD no .env) para autenticar na API."
            )
        resp = self._client.post("/api/v1/auth/login", json={"siape": siape, "senha": senha})
        resp.raise_for_status()
        self._token = resp.json()["access_token"]
        self._token_at = time.monotonic()
        self._creds = (siape, senha)

    def _headers(self) -> dict[str, str]:
        if self._token is None:
            self.login()
        # Baterias longas (E2 leva horas): renova o token a cada 30 min.
        elif time.monotonic() - self._token_at > 1800:
            self.login(*self._creds)
        return {"Authorization": f"Bearer {self._token}"}

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(4):
            try:
                resp = self._client.request(method, path, headers=self._headers(), **kwargs)
                if resp.status_code == 401 and attempt == 0:
                    self.login(*self._creds)
                    continue
                return resp
            except httpx.TransportError as exc:  # backend reiniciando / rede
                last_exc = exc
                time.sleep(2 * (attempt + 1))
        raise RuntimeError(f"API indisponível em {method} {path}: {last_exc}")

    def get(self, path: str, **kwargs: Any) -> Any:
        resp = self._request("GET", path, **kwargs)
        resp.raise_for_status()
        return resp.json()

    def post(self, path: str, json: Any = None) -> httpx.Response:
        return self._request("POST", path, json=json)

    def patch(self, path: str, json: Any = None) -> httpx.Response:
        return self._request("PATCH", path, json=json)

    # ------------------------------------------------------------- atalhos
    def health(self) -> bool:
        try:
            return self._client.get("/health", timeout=5).status_code == 200
        except Exception:
            return False

    def machines(self) -> list[dict[str, Any]]:
        return self.get("/api/v1/machines")

    def playbook_tools(self) -> list[dict[str, Any]]:
        return self.get("/api/v1/playbook/tools")["tools"]

    def preview_yaml(self) -> dict[str, Any]:
        resp = self.post("/api/v1/playbook/tools/preview-yaml")
        resp.raise_for_status()
        return resp.json()

    def create_test_run(self, name: str, machine_uuids: list[str], notes: str | None = None) -> dict[str, Any]:
        resp = self.post(
            "/api/v1/test-runs", json={"name": name, "notes": notes, "machine_uuids": machine_uuids}
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"Falha ao criar rodada ({resp.status_code}): {resp.text[:300]}")
        return resp.json()

    def test_run(self, run_id: str) -> dict[str, Any]:
        return self.get(f"/api/v1/test-runs/{run_id}")

    def sync_status(self, sync_id: str) -> dict[str, Any]:
        return self.get(f"/api/v1/sync/{sync_id}")


def find_machine(machines: list[dict[str, Any]], vm: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Localiza a máquina da VM na API: machine_uuid do config, senão hostname,
    senão IP."""
    if vm.get("machine_uuid"):
        for m in machines:
            if m["machine_uuid"] == vm["machine_uuid"]:
                return m
    hostname = (vm.get("hostname") or vm.get("name") or "").lower()
    for m in machines:
        if (m.get("hostname") or "").lower() == hostname:
            return m
    if vm.get("ip"):
        for m in machines:
            if m.get("ip") == vm["ip"]:
                return m
    return None
