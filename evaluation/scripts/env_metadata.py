"""Grava results/raw/environment_<run_id>.json antes de cada bateria
(protocolo, seção 2, item 5).

Uso isolado:  python env_metadata.py [--experiment E2]
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
from typing import Any, Optional

from lib.common import BACKEND_DIR, RAW_DIR, git_info, iso, load_config, load_dotenv, log, new_run_id, utc_now


def _host_info() -> dict[str, Any]:
    info: dict[str, Any] = {
        "so": platform.platform(),
        "python": platform.python_version(),
        "maquina": platform.machine(),
    }
    script = (
        "$c = Get-CimInstance Win32_Processor | Select-Object -First 1; "
        "$cs = Get-CimInstance Win32_ComputerSystem; $os = Get-CimInstance Win32_OperatingSystem; "
        "[pscustomobject]@{ cpu=$c.Name.Trim(); nucleos=$c.NumberOfCores; threads=$c.NumberOfLogicalProcessors; "
        "ram_gb=[math]::Round($cs.TotalPhysicalMemory/1GB,1); so_nome=$os.Caption; so_versao=$os.Version; "
        "so_build=$os.BuildNumber } | ConvertTo-Json"
    )
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, timeout=60,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            info.update(json.loads(proc.stdout))
    except Exception as exc:  # pragma: no cover - depende do host
        info["erro_cim"] = str(exc)
    return info


def _llm_info() -> dict[str, Any]:
    """Modelo e parâmetros como o backend os usa (temperatura lida do código)."""
    src = (BACKEND_DIR / "app" / "playbook_tools" / "resolver_agent.py").read_text(encoding="utf-8")
    temps = sorted(set(re.findall(r"temperature\"?\s*[:=]\s*([0-9.]+)", src)))
    timeout = re.search(r"^LLM_TIMEOUT_S\s*=\s*(\d+)", src, re.M)
    provider = "openai" if os.getenv("OPENAI_API_KEY") else ("openrouter" if os.getenv("OPEN_ROUTER_API_KEY") else None)
    model = os.getenv("OPENAI_MODEL") if provider == "openai" else os.getenv("OPEN_ROUTER_MODEL")
    return {
        "provedor": provider,
        "modelo": (model or ("gpt-4o-mini" if provider == "openai" else None)),
        "temperatura": [float(t) for t in temps],
        "response_format": "json_object",
        "timeout_s": int(timeout.group(1)) if timeout else None,
    }


def write_environment(
    experiment: str,
    run_id: Optional[str] = None,
    *,
    api: Any = None,
    hypervisor: Any = None,
    extra: Optional[dict[str, Any]] = None,
) -> tuple[str, dict[str, Any]]:
    load_dotenv()
    cfg = load_config()
    run_id = run_id or new_run_id()
    vm_names = [vm["name"] for vm in cfg.get("vms", [])]

    data: dict[str, Any] = {
        "run_id": run_id,
        "experiment": experiment,
        "timestamp": iso(utc_now()),
        "host": _host_info(),
        "git": git_info(),
        "llm": _llm_info(),
        "internet": cfg.get("ambiente", {}),
        "config_avaliacao": cfg,
        "synclab": {
            "eval_mode_no_env_local": os.getenv("SYNCLAB_EVAL_MODE"),
            "heartbeat_offline_minutes": os.getenv("SYNCLAB_HEARTBEAT_OFFLINE_MINUTES"),
        },
    }
    if hypervisor is not None:
        data["hipervisor"] = hypervisor.host_info()
        data["vms"] = hypervisor.describe(vm_names)
    if api is not None:
        try:
            machines = api.machines()
            data["maquinas_api"] = [
                {k: m.get(k) for k in ("hostname", "ip", "operating_system", "os_version", "machine_uuid", "is_online")}
                for m in machines
            ]
        except Exception as exc:
            data["maquinas_api_erro"] = str(exc)
    if extra:
        data.update(extra)

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    path = RAW_DIR / f"environment_{run_id}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    log(f"metadados do ambiente: {path}")
    if data["internet"].get("velocidade_internet_download_mbps") in (None, ""):
        log("AVISO: velocidade da internet não informada em eval_config.json -> ambiente.")
    if data["git"].get("arvore_suja"):
        log("AVISO: há alterações não commitadas; o commit registrado não reproduz exatamente o código usado.")
    return run_id, data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", default="AMBIENTE")
    parser.add_argument("--sem-api", action="store_true", help="não consulta a API do SyncLab")
    args = parser.parse_args()
    cfg = load_config()
    api = None
    if not args.sem_api:
        from lib.api import SyncLabAPI

        api = SyncLabAPI(cfg["api_url"])
        if not api.health():
            log("API fora do ar: metadados sem dados das máquinas.")
            api = None
    from lib.hypervisor import Hypervisor

    write_environment(args.experiment, api=api, hypervisor=Hypervisor.from_config(cfg))


if __name__ == "__main__":
    main()
