from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from app.machines.repository import MachineRepository
from app.auth.security import utcnow

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
_DATA_DIR = BASE_DIR / "ansible"

DEFAULT_ANSIBLE_USER = "administrador"
DEFAULT_ANSIBLE_PORT = 22
DEFAULT_ANSIBLE_CONNECTION = "ssh"
DEFAULT_ANSIBLE_SHELL_TYPE = "powershell"


def _env_path(env_key: str, default: Path) -> Path:
    raw = os.getenv(env_key)
    if not raw:
        return Path(default).expanduser().resolve()
    return Path(raw).expanduser().resolve()


@dataclass(frozen=True)
class AnsiblePaths:
    inventory_file: Path
    playbooks_dir: Path
    logs_dir: Path
    ssh_dir: Path
    ssh_private_key: Path
    ssh_known_hosts: Path

    @property
    def inventory_dir(self) -> Path:
        return self.inventory_file.parent

    @property
    def default_ansible_ssh_args(self) -> str:
        known_hosts = str(self.ssh_known_hosts)
        key = str(self.ssh_private_key)
        return (
            "-o BatchMode=yes"
            " -o StrictHostKeyChecking=accept-new"
            f" -o UserKnownHostsFile={known_hosts}"
            f" -o IdentitiesOnly=yes"
            f" -i {key}"
        )


def resolve_ansible_paths() -> AnsiblePaths:
    env_inv = os.getenv("SYNCLAB_INVENTORY_FILE")
    if env_inv:
        inventory_file = Path(env_inv).expanduser().resolve()
        inventory_dir = inventory_file.parent
    else:
        inventory_dir = _env_path(
            "SYNCLAB_INVENTORY_DIR", _DATA_DIR / "inventory"
        ).resolve()
        inventory_file = inventory_dir / "inventory.yml"
    playbooks_dir = _env_path("SYNCLAB_PLAYBOOKS_DIR", _DATA_DIR / "playbooks")
    logs_dir = _env_path("SYNCLAB_LOGS_DIR", _DATA_DIR / "logs")
    ssh_dir = _env_path("SYNCLAB_SSH_DIR", _DATA_DIR / "ssh")
    return AnsiblePaths(
        inventory_file=inventory_file,
        playbooks_dir=playbooks_dir,
        logs_dir=logs_dir,
        ssh_dir=ssh_dir,
        ssh_private_key=ssh_dir / "synclab_id_ed25519",
        ssh_known_hosts=ssh_dir / "known_hosts",
    )


_PATHS = resolve_ansible_paths()
ANSIBLE_DIR = _DATA_DIR
INVENTORY_DIR = _PATHS.inventory_dir
INVENTORY_FILE = _PATHS.inventory_file
PLAYBOOKS_DIR = _PATHS.playbooks_dir
LOGS_DIR = _PATHS.logs_dir
SSH_DIR = _PATHS.ssh_dir


def ensure_ansible_dirs(paths: Optional[AnsiblePaths] = None) -> AnsiblePaths:
    p = paths or resolve_ansible_paths()
    p.inventory_dir.mkdir(parents=True, exist_ok=True)
    p.playbooks_dir.mkdir(parents=True, exist_ok=True)
    p.logs_dir.mkdir(parents=True, exist_ok=True)
    p.ssh_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
    if not p.inventory_file.exists():
        p.inventory_file.write_text("all:\n  hosts:\n    {}\n", encoding="utf-8")
    if not p.ssh_known_hosts.exists():
        p.ssh_known_hosts.touch(mode=0o644, exist_ok=True)
    return p


def _sanitize_host_alias(value: str) -> str:
    allowed = []
    for ch in value:
        if ch.isalnum() or ch in "-_":
            allowed.append(ch)
        else:
            allowed.append("_")
    sanitized = "".join(allowed).strip("_") or "host"
    if sanitized and sanitized[0].isdigit():
        sanitized = f"host_{sanitized}"
    return sanitized


def _build_inventory_content(
    machines: list, paths: Optional[AnsiblePaths] = None
) -> str:
    p = paths or resolve_ansible_paths()
    ssh_args = p.default_ansible_ssh_args
    shell_type = DEFAULT_ANSIBLE_SHELL_TYPE
    lines: list[str] = [
        "all:",
        "  vars:",
        f"    ansible_connection: {DEFAULT_ANSIBLE_CONNECTION}",
        f"    ansible_user: {DEFAULT_ANSIBLE_USER}",
        f"    ansible_port: {DEFAULT_ANSIBLE_PORT}",
        f"    ansible_shell_type: {shell_type}",
        "    ansible_ssh_pipelining: true",
        "    ansible_scp_if_ssh: smart",
        f"    ansible_ssh_common_args: '{ssh_args}'",
        "    ansible_winrm_scheme: http",
        "    ansible_winrm_transport: ntlm",
        "    ansible_winrm_server_cert_validation: ignore",
        "    ansible_winrm_read_timeout_sec: 90",
        "    ansible_winrm_operation_timeout_sec: 90",
        "  hosts:",
    ]
    if not machines:
        lines.append("    {}")
        lines.append("")
        return "\n".join(lines)

    for record in machines:
        machine_uuid = str(record["machine_uuid"])
        hostname_raw = str(record["hostname"])
        hostname = _sanitize_host_alias(hostname_raw)
        host_key = machine_uuid
        ip = str(record["ip"])
        ansible_user = str(record.get("ssh_username") or DEFAULT_ANSIBLE_USER)
        ansible_port = int(record.get("ssh_port") or DEFAULT_ANSIBLE_PORT)
        ansible_connection = str(
            record.get("ansible_connection") or DEFAULT_ANSIBLE_CONNECTION
        )

        lines.extend(
            [
                f"    {host_key}:",
                f"      ansible_host: {ip}",
                f"      ansible_user: {ansible_user}",
                f"      ansible_connection: {ansible_connection}",
                f"      ansible_port: {ansible_port}",
                f"      ansible_shell_type: powershell",
                f"      ansible_shell_executable: C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe",
                f"      machine_uuid: {machine_uuid}",
                f"      machine_hostname: {hostname}",
                f"      ansible_host_display_name: {hostname_raw}",
            ]
        )
    lines.append("")
    return "\n".join(lines)


def generate_inventory(
    paths: Optional[AnsiblePaths] = None,
) -> tuple[str, int, AnsiblePaths]:
    p = ensure_ansible_dirs(paths)
    repository = MachineRepository()
    machines = repository.list_all()
    content = _build_inventory_content(machines, paths=p)
    return content, len(machines), p


# Rodadas de teste disparam várias sincronizações em paralelo, e cada uma
# reescreve o mesmo inventory.yml: sem lock, uma thread pode ler o arquivo
# pela metade enquanto outra escreve.
_WRITE_LOCK = threading.Lock()


def write_inventory(paths: Optional[AnsiblePaths] = None) -> Path:
    with _WRITE_LOCK:
        return _write_inventory_unlocked(paths)


def _write_inventory_unlocked(paths: Optional[AnsiblePaths] = None) -> Path:
    content, host_count, p = generate_inventory(paths)
    ensure_ansible_dirs(p)
    current = ""
    if p.inventory_file.exists():
        current = p.inventory_file.read_text(encoding="utf-8")
    if current == content:
        logger.info(
            "inventory.write.skip unchanged host_count=%s path=%s",
            host_count,
            p.inventory_file,
        )
        return p.inventory_file
    p.inventory_file.write_text(content, encoding="utf-8")
    logger.info(
        "inventory.write.done host_count=%s path=%s",
        host_count,
        p.inventory_file,
    )
    return p.inventory_file


def refresh_inventory() -> Path:
    return write_inventory()


def inventory_info() -> dict:
    path = write_inventory()
    _, host_count, _ = generate_inventory()
    return {
        "path": str(path),
        "host_count": int(host_count),
        "generated_at": utcnow(),
    }
