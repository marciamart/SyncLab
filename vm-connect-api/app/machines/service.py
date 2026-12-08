from __future__ import annotations

import logging
import os
from typing import Annotated, Any

from fastapi import Depends

from app.machines.repository import (
    MachineRecord,
    MachineRepository,
    generate_machine_uuid,
)
from app.schemas import (
    MachineHeartbeatRequest,
    MachineHeartbeatResponse,
    MachineRegisterRequest,
    MachineRegisterResponse,
    MachineStatusResponse,
    MachineResponse,
)
from app.auth.security import parse_datetime, utcnow

logger = logging.getLogger(__name__)

DEFAULT_HEARTBEAT_OFFLINE_MINUTES = 15


def heartbeat_offline_minutes() -> int:
    """Minutos sem heartbeat depois dos quais a maquina conta como offline.

    Precisa ser confortavelmente maior que o intervalo do agente (2 min), senao a
    maquina pisca entre online e offline mesmo funcionando: era o que acontecia
    com heartbeat de 30 min contra um limiar de 10.
    """
    raw = os.getenv("SYNCLAB_HEARTBEAT_OFFLINE_MINUTES")
    if not raw:
        return DEFAULT_HEARTBEAT_OFFLINE_MINUTES
    try:
        value = int(raw)
    except ValueError:
        logger.warning(
            "SYNCLAB_HEARTBEAT_OFFLINE_MINUTES invalido (%r); usando %s.",
            raw,
            DEFAULT_HEARTBEAT_OFFLINE_MINUTES,
        )
        return DEFAULT_HEARTBEAT_OFFLINE_MINUTES
    if value < 1:
        logger.warning(
            "SYNCLAB_HEARTBEAT_OFFLINE_MINUTES=%s e muito baixo; usando %s.",
            value,
            DEFAULT_HEARTBEAT_OFFLINE_MINUTES,
        )
        return DEFAULT_HEARTBEAT_OFFLINE_MINUTES
    return value


def is_machine_online(last_seen: Any) -> bool:
    parsed = parse_datetime(last_seen)
    if parsed is None:
        return False
    elapsed = (utcnow() - parsed).total_seconds()
    return elapsed <= heartbeat_offline_minutes() * 60


class MachineNotFoundError(Exception):
    pass


class DuplicateMachineError(Exception):
    pass


def get_machine_repository() -> MachineRepository:
    return MachineRepository()


def get_machine_service(
    repository: Annotated[MachineRepository, Depends(get_machine_repository)],
) -> MachineService:
    # Lazy import para evitar circular import com app.inventory.generator
    # (generator importa app.machines.repository -> __init__ importa service ->
    # se importar write_inventory no topo, generator ainda nao carregou).
    try:
        from app.inventory.generator import write_inventory as _lazy_write

        inventory_writer: Any = _lazy_write
    except Exception:
        inventory_writer = None
    return MachineService(repository=repository, inventory_writer=inventory_writer)


class MachineService:
    def __init__(
        self,
        repository: MachineRepository | None = None,
        inventory_writer: Any = None,
    ) -> None:
        self.repository = repository or MachineRepository()
        self._inventory_writer = inventory_writer

    def register(
        self, payload: MachineRegisterRequest
    ) -> MachineRegisterResponse:
        provided_uuid = getattr(payload, "machine_uuid", None)
        if provided_uuid and str(provided_uuid).strip():
            desired_uuid = str(provided_uuid).strip()
        else:
            desired_uuid = generate_machine_uuid()
        _, final_uuid = self.repository.upsert_machine(
            machine_uuid=desired_uuid,
            hostname=payload.hostname,
            ip=payload.ip,
            mac_address=payload.mac,
            operating_system=payload.os,
            os_version=payload.version,
            ansible_ready=True,
            bootstrap_completed=True,
        )
        logger.info(
            "machine.registered(upsert) uuid=%s hostname=%s ip=%s mac=%s",
            final_uuid,
            payload.hostname,
            payload.ip,
            payload.mac,
        )
        self._refresh_inventory()
        return MachineRegisterResponse(machine_uuid=final_uuid)

    def heartbeat(
        self, payload: MachineHeartbeatRequest
    ) -> MachineHeartbeatResponse:
        existing = self.repository.find_by_uuid(payload.machine_uuid)
        if existing is None:
            raise MachineNotFoundError("Maquina nao encontrada.")

        updated = self.repository.update_heartbeat(
            machine_uuid=payload.machine_uuid,
            hostname=payload.hostname,
            ip=payload.ip,
            mac_address=payload.mac,
            operating_system=payload.os,
            os_version=payload.version,
            heartbeat_ts=payload.timestamp,
        )
        if updated is None:
            raise MachineNotFoundError("Maquina nao encontrada.")
        logger.info(
            "machine.heartbeat uuid=%s hostname=%s ip=%s",
            payload.machine_uuid,
            payload.hostname,
            payload.ip,
        )
        self._refresh_inventory()
        return MachineHeartbeatResponse(status="online")

    def get_status(self, machine_uuid: str) -> MachineStatusResponse:
        record = self.repository.find_by_uuid(machine_uuid)
        if record is None:
            return MachineStatusResponse(
                registered=False,
                ansible_ready=False,
                last_seen=None,
            )
        return MachineStatusResponse(
            registered=True,
            ansible_ready=bool(record.get("ansible_ready")),
            last_seen=record.get("last_seen"),
        )

    def get_by_uuid(self, machine_uuid: str) -> MachineResponse:
        record = self.repository.find_by_uuid(machine_uuid)
        if record is None:
            raise MachineNotFoundError("Maquina nao encontrada.")
        return _to_machine_response(record)

    def list_machines(self) -> list[MachineResponse]:
        return [_to_machine_response(r) for r in self.repository.list_all()]

    def _refresh_inventory(self) -> None:
        if self._inventory_writer is None:
            try:
                from app.inventory.generator import refresh_inventory

                refresh_inventory()
            except Exception as exc:
                logger.warning("inventory.refresh.failed error=%s", exc)
            return
        try:
            self._inventory_writer()
        except Exception as exc:
            logger.warning("inventory.refresh.failed error=%s", exc)


def _to_machine_response(record: MachineRecord) -> MachineResponse:
    return MachineResponse(
        id=int(record["id"]),
        machine_uuid=str(record["machine_uuid"]),
        hostname=str(record["hostname"]),
        ip=str(record["ip"]),
        mac_address=str(record["mac_address"]),
        operating_system=str(record["operating_system"]),
        os_version=str(record["os_version"]),
        ansible_ready=bool(record["ansible_ready"]),
        bootstrap_completed=bool(record["bootstrap_completed"]),
        last_seen=record.get("last_seen"),
        is_online=is_machine_online(record.get("last_seen")),
        created_at=record["created_at"],
        updated_at=record["updated_at"],
    )
