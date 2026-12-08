from __future__ import annotations

import ipaddress
import re
import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class HealthResponse(BaseModel):
    status: str
    database: str


class ItemCreate(BaseModel):
    name: str
    description: str | None = None


class ItemResponse(BaseModel):
    id: int
    name: str
    description: str | None
    created_at: datetime


def _only_digits(value: str) -> str:
    cleaned = "".join(ch for ch in value if ch.isdigit())
    if not cleaned:
        raise ValueError("Deve conter apenas numeros.")
    return cleaned


_MAC_REGEX = re.compile(r"^([0-9A-Fa-f]{2}[:-]){5}([0-9A-Fa-f]{2})$")


class RegisterRequest(BaseModel):
    nome: str = Field(min_length=3, max_length=200)
    siape: str = Field(min_length=3, max_length=30)
    senha: str = Field(min_length=8, max_length=128)
    confirmar_senha: str = Field(min_length=8, max_length=128)

    model_config = ConfigDict(str_strip_whitespace=True)

    @field_validator("siape")
    @classmethod
    def validate_siape(cls, value: str) -> str:
        return _only_digits(value)

    @field_validator("confirmar_senha")
    @classmethod
    def validate_password_match(cls, value: str, info) -> str:
        senha = info.data.get("senha")
        if senha and value != senha:
            raise ValueError("A confirmacao de senha nao confere.")
        return value


class LoginRequest(BaseModel):
    siape: str = Field(min_length=3, max_length=30)
    senha: str = Field(min_length=8, max_length=128)

    model_config = ConfigDict(str_strip_whitespace=True)

    @field_validator("siape")
    @classmethod
    def validate_siape(cls, value: str) -> str:
        return _only_digits(value)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "Bearer"
    expires_at: datetime


class UserResponse(BaseModel):
    id: int
    nome: str
    siape: str
    created_at: datetime


class MessageResponse(BaseModel):
    message: str


def _normalize_mac(value: str) -> str:
    cleaned = value.strip().upper().replace("-", ":")
    if not _MAC_REGEX.match(cleaned):
        raise ValueError("Endereco MAC invalido.")
    return cleaned


def _validate_ip(value: str) -> str:
    raw = value.strip()
    try:
        ipaddress.IPv4Address(raw)
        return raw
    except Exception:
        pass
    try:
        ipaddress.IPv6Address(raw)
        return raw
    except Exception as exc:
        raise ValueError("Endereco IP invalido.") from exc


def _validate_uuid(value: str) -> str:
    raw = value.strip()
    try:
        parsed = uuid.UUID(raw)
        return str(parsed)
    except Exception as exc:
        raise ValueError("Machine UUID invalido.") from exc


_SUPPORTED_OS = (
    "windows",
    "linux",
    "macos",
)


def _validate_os(value: str) -> str:
    cleaned = value.strip()
    lowered = cleaned.lower()
    if not any(os_name in lowered for os_name in _SUPPORTED_OS):
        raise ValueError("Sistema operacional nao suportado.")
    return cleaned


class MachineRegisterRequest(BaseModel):
    hostname: str = Field(min_length=1, max_length=255)
    ip: str = Field(min_length=2, max_length=128)
    mac: str = Field(min_length=11, max_length=32)
    os: str = Field(min_length=2, max_length=200)
    version: str = Field(min_length=1, max_length=200)
    machine_uuid: str | None = Field(
        default=None,
        description="UUID persistido da maquina em C:\\ProgramData\\SyncLab\\machine.json. Se fornecido, server usa upsert (match por UUID ou MAC) para evitar duplicatas apos rebuild do banco.",
    )

    model_config = ConfigDict(str_strip_whitespace=True)

    @field_validator("ip")
    @classmethod
    def v_ip(cls, value: str) -> str:
        return _validate_ip(value)

    @field_validator("mac")
    @classmethod
    def v_mac(cls, value: str) -> str:
        return _normalize_mac(value)

    @field_validator("os")
    @classmethod
    def v_os(cls, value: str) -> str:
        return _validate_os(value)

    @field_validator("hostname")
    @classmethod
    def v_hostname(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("Hostname invalido.")
        return value.strip()

    @field_validator("machine_uuid")
    @classmethod
    def v_machine_uuid(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        return _validate_uuid(str(value))


class MachineRegisterResponse(BaseModel):
    machine_uuid: str


class MachineHeartbeatRequest(BaseModel):
    machine_uuid: str
    hostname: str = Field(min_length=1, max_length=255)
    ip: str = Field(min_length=2, max_length=128)
    mac: str = Field(min_length=11, max_length=32)
    os: str = Field(min_length=2, max_length=200)
    version: str = Field(min_length=1, max_length=200)
    timestamp: datetime | None = None

    model_config = ConfigDict(str_strip_whitespace=True)

    @field_validator("machine_uuid")
    @classmethod
    def v_uuid(cls, value: str) -> str:
        return _validate_uuid(value)

    @field_validator("ip")
    @classmethod
    def v_ip(cls, value: str) -> str:
        return _validate_ip(value)

    @field_validator("mac")
    @classmethod
    def v_mac(cls, value: str) -> str:
        return _normalize_mac(value)

    @field_validator("os")
    @classmethod
    def v_os(cls, value: str) -> str:
        return _validate_os(value)


class MachineHeartbeatResponse(BaseModel):
    status: str


class MachineStatusResponse(BaseModel):
    registered: bool
    ansible_ready: bool
    last_seen: datetime | None = None


class MachineResponse(BaseModel):
    id: int
    machine_uuid: str
    hostname: str
    ip: str
    mac_address: str
    operating_system: str
    os_version: str
    ansible_ready: bool
    bootstrap_completed: bool
    last_seen: datetime | None = None
    # Calculado pelo servidor a partir de SYNCLAB_HEARTBEAT_OFFLINE_MINUTES, para
    # que painel e verificacao de sincronizacao nunca discordem sobre o limiar.
    is_online: bool = False
    created_at: datetime
    updated_at: datetime


class PublicKeyResponse(BaseModel):
    public_key: str
    comment: str
    generated_at: datetime


class InventoryHost(BaseModel):
    ansible_host: str
    ansible_user: str = "administrador"
    ansible_connection: str = "ssh"
    ansible_port: int = 22


class InventoryFile(BaseModel):
    path: str
    host_count: int
    generated_at: datetime


_ONBOARDING_SESSION_STATUSES = ("pending", "completed", "expired", "used")


class OnboardingSessionCreateResponse(BaseModel):
    session_id: str
    expires_at: datetime


class OnboardingSessionCompleteRequest(BaseModel):
    session_token: str = Field(min_length=16, max_length=256)
    machine_uuid: str

    model_config = ConfigDict(str_strip_whitespace=True)

    @field_validator("machine_uuid")
    @classmethod
    def v_uuid(cls, value: str) -> str:
        return _validate_uuid(value)


class OnboardingSessionAttachMachineRequest(BaseModel):
    machine_uuid: str

    model_config = ConfigDict(str_strip_whitespace=True)

    @field_validator("machine_uuid")
    @classmethod
    def v_uuid(cls, value: str) -> str:
        return _validate_uuid(value)


class OnboardingSessionStatusResponse(BaseModel):
    session_id: str
    status: str
    machine_uuid: str | None = None
    expires_at: datetime
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


_SYNC_JOB_STATUSES = ("waiting", "running", "completed", "completed_with_errors", "failed")


class ToolSyncOutcomeResponse(BaseModel):
    """Resultado real de UMA ferramenta dentro de uma sincronização — vem da
    task de validação final (Test-Path real na VM), não do exit code do
    Ansible (que sozinho não prova que a ferramenta foi instalada)."""

    name: str
    display_name: str
    status: str  # "installed" | "already_installed" | "failed" | "unknown"
    message: str | None = None
    # Tempo da instalação desta ferramenta (protocolo de testes); None quando
    # a task dela não chegou a rodar.
    duration_seconds: float | None = None


class SyncStartRequest(BaseModel):
    machine_uuid: str

    model_config = ConfigDict(str_strip_whitespace=True)

    @field_validator("machine_uuid")
    @classmethod
    def v_uuid(cls, value: str) -> str:
        return _validate_uuid(value)


class SyncStartResponse(BaseModel):
    sync_id: str
    status: str


class SyncStatusResponse(BaseModel):
    sync_id: str
    machine_uuid: str
    status: str
    progress: int
    current_step: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    execution_time: int | None = None
    logs: str | None = None
    tool_results: list[ToolSyncOutcomeResponse] | None = None
    # Só preenchido com SYNCLAB_EVAL_MODE=true (scripts de avaliação do TCC).
    metrics: dict[str, Any] | None = None
    created_at: datetime
