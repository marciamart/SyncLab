"""Controle das VMs: Hyper-V automatizado via PowerShell, com modo "guiado"
(o script pausa, mostra a instrução e registra o horário da confirmação)
quando o Hyper-V não está disponível ou o config pede `manual`.

Os cmdlets do Hyper-V exigem um terminal como Administrador (ou usuário no
grupo "Administradores do Hyper-V").
"""
from __future__ import annotations

import json
import subprocess
from datetime import datetime
from typing import Any, Optional

from .common import log, utc_now


def _ps(script: str, timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def _q(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def hyperv_available() -> bool:
    try:
        proc = _ps("if (Get-Command Get-VM -ErrorAction SilentlyContinue) { Get-VM | Out-Null; 'ok' }", 60)
    except Exception:
        return False
    return proc.returncode == 0 and "ok" in proc.stdout


class Hypervisor:
    """`kind` = 'hyperv' ou 'manual'."""

    def __init__(self, kind: str) -> None:
        self.kind = kind

    @classmethod
    def from_config(cls, cfg: dict[str, Any]) -> "Hypervisor":
        wanted = (cfg.get("hypervisor") or "auto").lower()
        if wanted == "manual":
            return cls("manual")
        if hyperv_available():
            return cls("hyperv")
        if wanted == "hyperv":
            raise RuntimeError(
                "Hyper-V não respondeu (Get-VM). Rode o terminal como Administrador "
                "ou use \"hypervisor\": \"manual\" no eval_config.json."
            )
        log("Hyper-V não detectado: usando modo guiado (manual).")
        return cls("manual")

    # ------------------------------------------------------------------ guiado
    @staticmethod
    def _guided(instruction: str) -> datetime:
        print("\n" + "=" * 70)
        print("AÇÃO MANUAL NECESSÁRIA:")
        print("  " + instruction)
        input("Pressione ENTER assim que a ação for concluída... ")
        t = utc_now()
        log(f"confirmado pela autora em {t.isoformat()}")
        return t

    def _run(self, script: str, what: str, timeout: int = 600) -> None:
        proc = _ps(script, timeout)
        if proc.returncode != 0:
            raise RuntimeError(f"{what} falhou: {(proc.stderr or proc.stdout).strip()[:500]}")

    # ------------------------------------------------------------------ ações
    def restore_snapshot(self, vm: str, snapshot: str) -> datetime:
        if self.kind == "manual":
            return self._guided(f"Restaure o snapshot/checkpoint '{snapshot}' da VM '{vm}'.")
        self._run(
            f"Restore-VMCheckpoint -VMName {_q(vm)} -Name {_q(snapshot)} -Confirm:$false",
            f"Restore-VMCheckpoint {vm}/{snapshot}",
        )
        return utc_now()

    def start(self, vm: str) -> datetime:
        if self.kind == "manual":
            return self._guided(f"Ligue a VM '{vm}'.")
        self._run(
            f"$v = Get-VM -Name {_q(vm)}; if ($v.State -ne 'Running') {{ Start-VM -VM $v }}",
            f"Start-VM {vm}",
        )
        return utc_now()

    def turn_off(self, vm: str) -> datetime:
        if self.kind == "manual":
            return self._guided(f"Desligue a VM '{vm}' (desligamento forçado).")
        self._run(
            f"$v = Get-VM -Name {_q(vm)}; if ($v.State -ne 'Off') {{ Stop-VM -VM $v -TurnOff -Force }}",
            f"Stop-VM {vm}",
        )
        return utc_now()

    def describe(self, vm_names: list[str]) -> list[dict[str, Any]]:
        """Recursos de cada VM para o arquivo de metadados do ambiente."""
        if self.kind != "hyperv":
            return [{"name": n, "fonte": "nao_coletado_modo_manual"} for n in vm_names]
        names = ",".join(_q(n) for n in vm_names)
        script = (
            f"Get-VM -Name {names} | ForEach-Object {{ [pscustomobject]@{{"
            "name=$_.Name; state=[string]$_.State; vcpu=$_.ProcessorCount; "
            "memoria_inicial_mb=[math]::Round($_.MemoryStartup/1MB); "
            "memoria_dinamica=$_.DynamicMemoryEnabled; geracao=$_.Generation; "
            "versao_config=[string]$_.Version; "
            "checkpoints=@(Get-VMCheckpoint -VM $_ | ForEach-Object Name) }} }} | ConvertTo-Json -Depth 4"
        )
        proc = _ps(script, 120)
        if proc.returncode != 0 or not proc.stdout.strip():
            return [{"name": n, "erro": (proc.stderr or "").strip()[:300]} for n in vm_names]
        data = json.loads(proc.stdout)
        return data if isinstance(data, list) else [data]

    def host_info(self) -> Optional[dict[str, Any]]:
        if self.kind != "hyperv":
            return {"hipervisor": "manual (nao detectado)"}
        script = (
            "$vmms = (Get-Item \"$env:SystemRoot\\System32\\vmms.exe\").VersionInfo.ProductVersion; "
            "$h = Get-VMHost; [pscustomobject]@{ hipervisor='Hyper-V'; versao=$vmms; "
            "versoes_config_vm_suportadas=@(Get-VMHostSupportedVersion | ForEach-Object { [string]$_.Version }); "
            "switches=@(Get-VMSwitch | ForEach-Object { \"$($_.Name) ($($_.SwitchType))\" }); "
            "processadores_logicos=$h.LogicalProcessorCount } | ConvertTo-Json -Depth 3"
        )
        proc = _ps(script, 120)
        if proc.returncode != 0:
            return {"hipervisor": "Hyper-V", "erro": proc.stderr.strip()[:300]}
        return json.loads(proc.stdout)
