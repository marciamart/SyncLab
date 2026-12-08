"""Verificação de conectividade antes de qualquer experimento (protocolo, seção 3).

Para cada VM do eval_config.json confirma:
  1. o container do backend alcança a porta 22 da VM;
  2. a VM está registrada e online na API (heartbeat recente);
  3. a VM tem acesso à internet (community.chocolatey.org:443), testado
     de dentro da VM por um comando Ansible ad-hoc disparado do container —
     o mesmo caminho SSH + chave Ed25519 da sincronização.

Uso:  python check_env.py [--vms LAB-PC01 LAB-PC02]
Sai com código 1 se qualquer verificação falhar.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import timedelta

from lib.api import SyncLabAPI, find_machine
from lib.common import load_config, load_dotenv, log, parse_iso, utc_now


def _docker_exec(container: str, args: list[str], timeout: int = 90) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", "exec", container, *args], capture_output=True, text=True, timeout=timeout
    )


def check_port22(container: str, ip: str) -> tuple[bool, str]:
    code = (
        "import socket,sys\n"
        f"s=socket.create_connection(('{ip}',22),timeout=5);s.close();print('ok')"
    )
    try:
        proc = _docker_exec(container, ["python3", "-c", code], timeout=30)
    except Exception as exc:
        return False, f"docker exec falhou: {exc}"
    if proc.returncode == 0 and "ok" in proc.stdout:
        return True, "porta 22 aberta"
    lines = (proc.stderr or proc.stdout).strip().splitlines()
    return False, lines[-1][:200] if lines else "sem resposta"


def check_internet(container: str, inventory: str, machine_uuid: str) -> tuple[bool, str]:
    ps = (
        "$r = Test-NetConnection community.chocolatey.org -Port 443 -WarningAction SilentlyContinue; "
        "if ($r.TcpTestSucceeded) { 'internet-ok' } else { 'internet-falhou' }"
    )
    args = [
        "ansible", machine_uuid, "-i", inventory,
        "-m", "ansible.windows.win_shell", "-a", ps,
    ]
    try:
        proc = _docker_exec(container, args, timeout=180)
    except Exception as exc:
        return False, f"ansible ad-hoc falhou: {exc}"
    out = proc.stdout + proc.stderr
    if "internet-ok" in out:
        return True, "chocolatey.org:443 acessível"
    if "UNREACHABLE" in out:
        return False, "Ansible não alcançou a VM (UNREACHABLE)"
    return False, (out.strip().splitlines() or ["sem saída"])[-1][:200]


def run_checks(cfg: dict, vm_names: list[str] | None = None, *, quiet: bool = False) -> bool:
    api = SyncLabAPI(cfg["api_url"])
    container = cfg["backend_container"]
    inventory = cfg.get("inventory_in_container", "/srv/data/inventory/inventory.yml")
    vms = [vm for vm in cfg["vms"] if not vm_names or vm["name"] in vm_names]

    all_ok = True
    rows: list[tuple[str, str, bool, str]] = []
    if not api.health():
        print(f"FALHA  API {cfg['api_url']}/health não respondeu. O Docker está rodando?")
        return False
    machines = api.machines()
    # Garante que o inventory.yml do container existe e está atualizado
    # (normalmente ele só é gravado no início de uma sincronização).
    inv = api.post("/api/v1/sync/inventory/update")
    if inv.status_code != 200:
        print(f"FALHA  não foi possível atualizar o inventário ({inv.status_code}): {inv.text[:200]}")
        all_ok = False
    offline_limit = timedelta(minutes=15)

    for vm in vms:
        machine = find_machine(machines, vm)
        ip = (machine or {}).get("ip") or vm.get("ip")
        ok, msg = check_port22(container, ip)
        rows.append((vm["name"], "porta 22 (container -> VM)", ok, f"{ip}: {msg}"))

        if machine is None:
            rows.append((vm["name"], "registrada na API", False, "hostname/IP não encontrado em /api/v1/machines"))
            rows.append((vm["name"], "internet na VM", False, "não testado (máquina não registrada)"))
            continue
        last_seen = parse_iso(machine.get("last_seen"))
        age = (utc_now() - last_seen) if last_seen else None
        online = bool(machine.get("is_online")) and machine.get("ansible_ready")
        rows.append((
            vm["name"], "online no painel (heartbeat)", online,
            f"is_online={machine.get('is_online')} ansible_ready={machine.get('ansible_ready')} "
            f"último heartbeat há {int(age.total_seconds())}s" if age else "sem heartbeat",
        ))
        if age and age > offline_limit:
            rows.append((vm["name"], "heartbeat recente", False, "último heartbeat há mais de 15 min"))
        ok, msg = check_internet(container, inventory, machine["machine_uuid"])
        rows.append((vm["name"], "internet na VM", ok, msg))

    for name, what, ok, msg in rows:
        all_ok &= ok
        if not quiet or not ok:
            print(f"{'OK   ' if ok else 'FALHA'}  {name:<10} {what:<30} {msg}")
    return all_ok


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--vms", nargs="*", help="limita a verificação a estas VMs (nome no config)")
    args = parser.parse_args()
    load_dotenv()
    ok = run_checks(load_config(), args.vms)
    log("ambiente OK" if ok else "há falhas no ambiente - corrija antes de executar os experimentos")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
