from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

from app.auth.security import utcnow
from app.inventory.generator import AnsiblePaths, ensure_ansible_dirs, resolve_ansible_paths

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
_DEFAULT_PATHS = resolve_ansible_paths()
DEFAULT_PLAYBOOKS_DIR = _DEFAULT_PATHS.playbooks_dir
DEFAULT_LOGS_DIR = _DEFAULT_PATHS.logs_dir
DEFAULT_INVENTORY_FILE = _DEFAULT_PATHS.inventory_file

SUPPORTED_CONNECTIONS = {
    "ssh",
    "local",
    "winrm",
    "psrp",
}

_TASK_LINE_RE = re.compile(r"^TASK\s*\[([^\]]+)\]")


def _stream_pipe_lines(
    pipe: Any, out: list[str], on_line: Optional[Callable[[str], None]]
) -> None:
    """Lê um pipe de subprocesso linha a linha, guardando tudo em `out` e
    chamando `on_line` (se houver) assim que cada linha chega — é o que
    permite refletir o progresso EM TEMPO REAL (antes só era possível depois
    do processo inteiro terminar, o que podia levar 20+ minutos)."""
    try:
        for raw_line in iter(pipe.readline, ""):
            line = raw_line.rstrip("\r\n")
            out.append(line)
            if on_line is not None:
                try:
                    on_line(line)
                except Exception:  # pragma: no cover - callback do chamador nunca derruba o runner
                    logger.exception("ansible.stream.on_line.callback.failed")
    finally:
        try:
            pipe.close()
        except Exception:
            pass


@dataclass
class AnsibleRunResult:
    playbook: str
    inventory: str
    started_at: datetime
    finished_at: datetime | None = None
    success: bool = False
    exit_code: int | None = None
    stdout: list[str] = field(default_factory=list)
    stderr: list[str] = field(default_factory=list)
    error_message: str | None = None
    log_path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if self.started_at:
            data["started_at"] = self.started_at.isoformat()
        if self.finished_at:
            data["finished_at"] = self.finished_at.isoformat()
        return data


def ensure_playbook_dirs(paths: Optional[AnsiblePaths] = None) -> AnsiblePaths:
    p = ensure_ansible_dirs(paths)
    global DEFAULT_PLAYBOOKS_DIR, DEFAULT_LOGS_DIR, DEFAULT_INVENTORY_FILE
    DEFAULT_PLAYBOOKS_DIR = p.playbooks_dir
    DEFAULT_LOGS_DIR = p.logs_dir
    DEFAULT_INVENTORY_FILE = p.inventory_file
    if not p.inventory_file.exists():
        p.inventory_file.write_text("all:\n  hosts:\n    {}\n", encoding="utf-8")
    _write_default_playbook(p)
    return p


def _write_default_playbook(paths: Optional[AnsiblePaths] = None) -> None:
    p = paths or ensure_playbook_dirs(paths)
    ping_path = p.playbooks_dir / "ping_all.yml"
    if not ping_path.exists():
        ping_lines = [
            "---",
            "- name: SyncLab - Ping de conectividade em todas as maquinas",
            "  hosts: all",
            "  gather_facts: false",
            "  tasks:",
            "    - name: Testar conectividade via modulo ping (Windows via WinRM ou PSRP)",
            "      ansible.windows.win_ping:",
            "      when: ansible_connection in ['winrm', 'psrp']",
            "",
            "    - name: Testar conectividade via shell powershell (Windows via SSH)",
            '      ansible.builtin.raw: Write-Output "pong"',
            "      register: _ssh_pong",
            "      changed_when: false",
            "      failed_when: >",
            "        ('pong' not in (_ssh_pong.stdout or ''))",
            "        and ('pong' not in (_ssh_pong.stderr or ''))",
            "      when: ansible_connection == 'ssh'",
            "",
        ]
        ping_path.write_text("\n".join(ping_lines), encoding="utf-8")

    default_profile_path = p.playbooks_dir / "default_profile.yml"
    if default_profile_path.exists():
        return
    choco_exe = r"C:\ProgramData\chocolatey\bin\choco.exe"
    default_profile = "\n".join(
        [
            "---",
            "- name: SyncLab - Perfil Padrao de preparacao para laboratorio",
            "  hosts: all",
            "  gather_facts: false",
            "  tasks:",
            "    - name: Validar conectividade Windows via win_ping (WinRM/PSRP)",
            "      ansible.windows.win_ping:",
            "      when: ansible_connection in ['winrm', 'psrp']",
            "",
            "    - name: Validar conectividade Windows via PowerShell STDOUT (SSH)",
            '      ansible.builtin.raw: Write-Output "synclab-ping-ok"',
            "      register: _connectivity_probe",
            "      changed_when: false",
            "      failed_when: >",
            "        ('synclab-ping-ok' not in (_connectivity_probe.stdout or ''))",
            "        and ('synclab-ping-ok' not in (_connectivity_probe.stderr or ''))",
            "      when: ansible_connection == 'ssh'",
            "",
            "    - name: Garantir diretorio temporario SyncLab",
            "      ansible.windows.win_file:",
            "        path: C:\\Temp\\SyncLab",
            "        state: directory",
            "",
            "    - name: Instalar Chocolatey (gerenciador de pacotes Windows)",
            "      ansible.windows.win_shell: |",
            "        $ErrorActionPreference = 'Continue'",
            f"        $choco = '{choco_exe}'",
            "        if (Test-Path $choco) { Write-Output 'chocolatey_jah_instalado'; exit 0 }",
            "        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 3072",
            "        $installPs1 = 'C:\\Temp\\SyncLab\\chocolatey-install.ps1'",
            "        try {",
            "          Invoke-WebRequest -UseBasicParsing -Uri 'https://community.chocolatey.org/install.ps1' -OutFile $installPs1 -TimeoutSec 300 -ErrorAction Stop",
            "        } catch {",
            "          Write-Output \"choco_download_fallback_offline_installer_err=$($_.Exception.Message)\"",
            "          try {",
            "            $offline = 'https://github.com/chocolatey/choco/releases/download/2.3.0/chocolatey.v2.3.0.zip'",
            "            $zip = 'C:\\Temp\\SyncLab\\choco-offline.zip'",
            "            Invoke-WebRequest -UseBasicParsing -Uri $offline -OutFile $zip -TimeoutSec 600 -ErrorAction Stop",
            "            $dst = 'C:\\ProgramData\\chocolatey'",
            "            New-Item -ItemType Directory -Path $dst -Force -ErrorAction SilentlyContinue | Out-Null",
            "            Expand-Archive -LiteralPath $zip -DestinationPath $dst -Force -ErrorAction Stop",
            "            if (Test-Path (Join-Path $dst 'bin\\choco.exe')) {",
            "              & (Join-Path $dst 'bin\\RefreshEnv.cmd') 2>$null | Out-Null",
            "              Write-Output 'chocolatey_instalado_offline_com_sucesso'",
            "              exit 0",
            "            }",
            "          } catch {",
            "            Write-Output \"choco_offline_err=$($_.Exception.Message)\"",
            "          }",
            "          exit 0",
            "        }",
            "        $env:ChocolateyInstall = 'C:\\ProgramData\\chocolatey'",
            "        try {",
            "          & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installPs1 2>&1 | ForEach-Object { Write-Output $_ }",
            "        } catch {",
            "          Write-Output \"choco_install_script_err=$($_.Exception.Message)\"",
            "        }",
            "        exit 0",
            "      args:",
            f"        creates: {choco_exe}",
            "      register: choco_install",
            "      ignore_errors: true",
            "      failed_when: false",
            "",
            "    - name: Atualizar PATH da maquina com Chocolatey bin",
            "      ansible.windows.win_path:",
            "        elements:",
            "          - C:\\ProgramData\\chocolatey\\bin",
            "        scope: machine",
            "        state: present",
            "      ignore_errors: true",
            "      register: choco_path",
            "      failed_when: false",
            "",
            "    - name: Instalar Java 19 (Chocolatey com 8 nomes de fallback + ZIP oficial Microsoft)",
            "      ansible.windows.win_shell: |",
            "        $ErrorActionPreference = 'Continue'",
            f"        $choco = '{choco_exe}'",
            "        $javaPaths = @(",
            "          'C:\\Program Files\\Microsoft\\jdk-19.0.2-hotspot\\bin\\java.exe',",
            "          'C:\\Program Files\\Eclipse Adoptium\\jdk-19.0.2.7-hotspot\\bin\\java.exe',",
            "          'C:\\Program Files\\Java\\jdk-19\\bin\\java.exe',",
            "          'C:\\Program Files\\Zulu\\zulu-19\\bin\\java.exe',",
            "          'C:\\Program Files\\Zulu\\zulu-17\\bin\\java.exe',",
            "          'C:\\Program Files\\Eclipse Adoptium\\temurin-17.jdk\\bin\\java.exe',",
            "          'C:\\Program Files\\Eclipse Adoptium\\temurin-19.jdk\\bin\\java.exe'",
            "        )",
            "        function Test-JavaInstalled {",
            "          foreach ($p in $javaPaths) { if (Test-Path $p) { return $true } }",
            "          return $false",
            "        }",
            "        if (Test-JavaInstalled) { Write-Output 'java_jah_instalado'; exit 0 }",
            "        if (Test-Path $choco) {",
            "          try { & $choco feature enable --name=allowGlobalConfirmation --no-color 2>&1 | ForEach-Object { Write-Output $_ } } catch {}",
            "          $pkgs = @(",
            "            'microsoft-openjdk19', 'microsoft-openjdk-19', 'microsoft-jdk19',",
            "            'openjdk19', 'temurin19', 'temurin', 'zulu19', 'zulu17'",
            "          )",
            "          foreach ($pkg in $pkgs) {",
            "            if (Test-JavaInstalled) { Write-Output 'java_conseguido_apos_choco_pkg_anterior'; break }",
            "            Write-Output \"--- choco tentando pacote: $pkg ---\"",
            "            try {",
            "              & $choco install $pkg -y --no-progress --limit-output --timeout 2400 --ignore-checksums --accept-license 2>&1 | ForEach-Object { Write-Output $_ }",
            "            } catch { Write-Output \"choco_${pkg}_err=$($_.Exception.Message)\" }",
            "            Start-Sleep -Seconds 2",
            "          }",
            "        } else {",
            "          Write-Output 'chocolatey_nao_instalado_java_vai_para_zip_fallback'",
            "        }",
            "        if (Test-JavaInstalled) { Write-Output 'java_instalado_via_chocolatey'; exit 0 }",
            "        Write-Output 'java_nao_instalado_via_chocolatey_usando_zip_oficial_microsoft'",
            "        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 3072",
            "        $zipUrl = 'https://aka.ms/download-jdk/microsoft-jdk-19.0.2-windows-x64.zip'",
            "        $zipFile = 'C:\\Temp\\SyncLab\\microsoft-jdk-19.0.2-windows-x64.zip'",
            "        $parent = 'C:\\Program Files\\Microsoft'",
            "        $finalDir = 'C:\\Program Files\\Microsoft\\jdk-19.0.2-hotspot'",
            "        try {",
            "          if (-not (Test-Path $zipFile)) {",
            "            Invoke-WebRequest -UseBasicParsing -Uri $zipUrl -OutFile $zipFile -TimeoutSec 900 -ErrorAction Stop",
            "          }",
            "          if (Test-Path $zipFile) {",
            "            New-Item -ItemType Directory -Path $parent -Force -ErrorAction SilentlyContinue | Out-Null",
            "            Expand-Archive -LiteralPath $zipFile -DestinationPath $parent -Force -ErrorAction Stop",
            "            $unpackedParent = Join-Path $parent 'jdk-19.0.2+7'",
            "            if ((Test-Path $unpackedParent) -and -not (Test-Path $finalDir)) {",
            "              Rename-Item -LiteralPath $unpackedParent -NewName 'jdk-19.0.2-hotspot' -Force -ErrorAction Stop",
            "            } elseif ((Test-Path $unpackedParent) -and (Test-Path $finalDir)) {",
            "              Copy-Item -LiteralPath (Join-Path $unpackedParent '*') -Destination $finalDir -Recurse -Force -ErrorAction SilentlyContinue",
            "            }",
            "          }",
            "        } catch {",
            "          Write-Output \"java_zip_fallback_err=$($_.Exception.Message)\"",
            "        }",
            "        if (Test-JavaInstalled) { Write-Output 'java_instalado_via_zip_oficial_com_sucesso' }",
            "        else { Write-Output 'java_NAO_conseguido_mesmo_com_fallback_zip' }",
            "        exit 0",
            "      register: java_install",
            "      ignore_errors: true",
            "      failed_when: false",
            "",
            "    - name: Garantir Path da maquina com Java (caminhos conhecidos)",
            "      ansible.windows.win_path:",
            "        elements:",
            "          - C:\\Program Files\\Microsoft\\jdk-19.0.2-hotspot\\bin",
            "          - C:\\Program Files\\Eclipse Adoptium\\jdk-19.0.2.7-hotspot\\bin",
            "          - C:\\Program Files\\Java\\jdk-19\\bin",
            "          - C:\\Program Files\\Zulu\\zulu-19\\bin",
            "          - C:\\Program Files\\Zulu\\zulu-17\\bin",
            "          - C:\\Program Files\\Eclipse Adoptium\\temurin-17.jdk\\bin",
            "          - C:\\Program Files\\Eclipse Adoptium\\temurin-19.jdk\\bin",
            "        scope: machine",
            "        state: present",
            "      ignore_errors: true",
            "      register: java_path",
            "      failed_when: false",
            "",
            "    - name: Definir JAVA_HOME na maquina (primeiro caminho que existir)",
            "      ansible.windows.win_shell: |",
            "        $ErrorActionPreference = 'Continue'",
            "        $candidates = @(",
            "          'C:\\Program Files\\Microsoft\\jdk-19.0.2-hotspot',",
            "          'C:\\Program Files\\Eclipse Adoptium\\jdk-19.0.2.7-hotspot',",
            "          'C:\\Program Files\\Java\\jdk-19',",
            "          'C:\\Program Files\\Zulu\\zulu-19',",
            "          'C:\\Program Files\\Zulu\\zulu-17',",
            "          'C:\\Program Files\\Eclipse Adoptium\\temurin-17.jdk',",
            "          'C:\\Program Files\\Eclipse Adoptium\\temurin-19.jdk'",
            "        )",
            "        $final = $null",
            "        foreach ($c in $candidates) { if (Test-Path (Join-Path $c 'bin\\java.exe')) { $final = $c; break } }",
            "        if ($final) {",
            "          try { [Environment]::SetEnvironmentVariable('JAVA_HOME', $final, 'Machine') ; Write-Output \"JAVA_HOME=$final\" }",
            "          catch { Write-Output \"JAVA_HOME_err=$($_.Exception.Message)\" }",
            "        } else {",
            "          Write-Output 'JAVA_HOME_nao_definido (java nao encontrado)'",
            "        }",
            "        exit 0",
            "      register: java_home",
            "      ignore_errors: true",
            "      failed_when: false",
            "",
            "    - name: Validacao final - softwares instalados (caminhos completos, nao depende PATH)",
            "      ansible.windows.win_shell: |",
            "        $ErrorActionPreference = 'Continue'",
            "        function Show-Version($label, $paths, $cmd) {",
            "          foreach ($p in $paths) {",
            "            if (Test-Path $p) {",
            "              if ($cmd) { & $p @cmd 2>&1 | Select-Object -First 2 | ForEach-Object { Write-Output \"[$label] $_\" } }",
            "              else { Write-Output \"[$label] encontrado em $p\" }",
            "              return",
            "            }",
            "          }",
            "          Write-Output \"[$label] NAO ENCONTRADO\"",
            "        }",
            f"        $chocoP = '{choco_exe}'",
            "        Show-Version 'Chocolatey' @($chocoP) @('--version')",
            "        Show-Version 'Java' @(",
            "          'C:\\Program Files\\Microsoft\\jdk-19.0.2-hotspot\\bin\\java.exe',",
            "          'C:\\Program Files\\Eclipse Adoptium\\jdk-19.0.2.7-hotspot\\bin\\java.exe',",
            "          'C:\\Program Files\\Java\\jdk-19\\bin\\java.exe',",
            "          'C:\\Program Files\\Zulu\\zulu-19\\bin\\java.exe',",
            "          'C:\\Program Files\\Zulu\\zulu-17\\bin\\java.exe',",
            "          'C:\\Program Files\\Eclipse Adoptium\\temurin-17.jdk\\bin\\java.exe',",
            "          'C:\\Program Files\\Eclipse Adoptium\\temurin-19.jdk\\bin\\java.exe'",
            "        ) @('-version')",
            "        $jh = [Environment]::GetEnvironmentVariable('JAVA_HOME', 'Machine')",
            "        if ($jh) { Write-Output \"[JAVA_HOME] Machine=$jh\" } else { Write-Output '[JAVA_HOME] NAO DEFINIDO' }",
            "        exit 0",
            "      register: validation_final",
            "      ignore_errors: true",
            "      failed_when: false",
            "",
        ]
    )
    default_profile_path.write_text(default_profile, encoding="utf-8")


class AnsibleRunner:
    def __init__(
        self,
        inventory_file: Path | str | None = None,
        playbooks_dir: Path | str | None = None,
        logs_dir: Path | str | None = None,
        ansible_binary: str | None = None,
        ansible_paths: Optional[AnsiblePaths] = None,
    ) -> None:
        self._paths = ensure_playbook_dirs(ansible_paths)
        if inventory_file is not None:
            self.inventory_file = Path(inventory_file)
        else:
            self.inventory_file = self._paths.inventory_file
        if playbooks_dir is not None:
            self.playbooks_dir = Path(playbooks_dir)
        else:
            self.playbooks_dir = self._paths.playbooks_dir
        if logs_dir is not None:
            self.logs_dir = Path(logs_dir)
        else:
            self.logs_dir = self._paths.logs_dir
        self.ansible_binary = (
            ansible_binary or shutil.which("ansible-playbook") or "ansible-playbook"
        )

    def is_ansible_available(self) -> bool:
        try:
            proc = subprocess.run(
                [self.ansible_binary, "--version"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            return proc.returncode == 0
        except Exception:
            return False

    def run_playbook(
        self,
        playbook_name: str | None = None,
        *,
        playbook_path: str | Path | None = None,
        limit: str | None = None,
        extra_vars: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        verbosity: int = 0,
        user: str | None = None,
        connection: str | None = None,
        timeout_seconds: int = 600,
        on_task: Callable[[str], None] | None = None,
    ) -> AnsibleRunResult:
        ensure_playbook_dirs(self._paths)
        if playbook_path is not None:
            final_playbook_path = Path(playbook_path)
            if not final_playbook_path.exists():
                raise ValueError(
                    f"Playbook path não encontrado: {final_playbook_path}"
                )
            playbook_ref = final_playbook_path.name
        elif playbook_name is not None:
            final_playbook_path = self._resolve_playbook_path(playbook_name)
            playbook_ref = playbook_name
        else:
            raise ValueError(
                "Informe playbook_name OU playbook_path."
            )
        started_at = utcnow()
        result = AnsibleRunResult(
            playbook=str(final_playbook_path),
            inventory=str(self.inventory_file),
            started_at=started_at,
        )

        if not self.inventory_file.exists():
            result.success = False
            result.finished_at = utcnow()
            result.error_message = (
                f"Arquivo de inventario nao encontrado: {self.inventory_file}. "
                "Rode Atualizar Inventario na UI primeiro."
            )
            return result

        has_hosts = True
        try:
            inv_bin = shutil.which("ansible-inventory") or "ansible-inventory"
            inv_check = subprocess.run(
                [inv_bin, "-i", str(self.inventory_file), "--list"],
                capture_output=True,
                text=True,
                timeout=60,
            )
            parsed = None
            if inv_check.returncode == 0 and inv_check.stdout.strip():
                try:
                    parsed = json.loads(inv_check.stdout)
                except Exception:
                    parsed = None
            if isinstance(parsed, dict):
                meta = (parsed.get("_meta") or {}).get("hostvars") or {}
                all_group = (parsed.get("all") or {}).get("hosts") or []
                if len(meta) == 0 and len(all_group) == 0:
                    has_hosts = False
                    result.stdout = list((inv_check.stdout or "").splitlines())
                    result.stderr = list((inv_check.stderr or "").splitlines())
            else:
                result.stdout = list((inv_check.stdout or "").splitlines())
                result.stderr = list((inv_check.stderr or "").splitlines())
        except Exception as exc:
            logger.warning("ansible.inventory.check.failed error=%s", exc)

        if not has_hosts:
            result.success = False
            result.finished_at = utcnow()
            result.error_message = (
                "Inventario Ansible esta vazio (nenhuma maquina cadastrada). "
                "Conclua o onboarding da VM antes de sincronizar."
            )
            return result

        if limit:
            matched = True
            try:
                inv_bin = shutil.which("ansible-inventory") or "ansible-inventory"
                match_cmd = [inv_bin, "-i", str(self.inventory_file), "--host", str(limit)]
                inv_match = subprocess.run(
                    match_cmd,
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                if inv_match.returncode != 0:
                    matched = False
                    result.stdout = list((inv_match.stdout or "").splitlines())
                    result.stderr = list((inv_match.stderr or "").splitlines())
                else:
                    try:
                        parsed = json.loads(inv_match.stdout) if inv_match.stdout.strip() else None
                        if not isinstance(parsed, dict) or not parsed:
                            matched = False
                    except Exception:
                        pass
            except Exception as exc:
                logger.warning("ansible.limit.check.failed error=%s", exc)
            if not matched:
                result.success = False
                result.finished_at = utcnow()
                result.error_message = (
                    f"Ansible nao encontrou host correspondente ao --limit='{limit}'."
                    " Confira se a maquina esta cadastrada (UUID correto no inventory.yml),"
                    " clique em 'Atualizar inventario' e reexecute a sincronizacao."
                )
                return result

        cmd: list[str] = [self.ansible_binary]
        cmd += ["-i", str(self.inventory_file)]
        if limit:
            cmd += ["--limit", limit]
        if tags:
            cmd += ["--tags", ",".join(tags)]
        if user:
            cmd += ["-u", user]
        if connection:
            if connection not in SUPPORTED_CONNECTIONS:
                raise ValueError(f"Conexao ansible nao suportada: {connection}")
            cmd += ["-c", connection]
        if extra_vars:
            cmd += ["--extra-vars", json.dumps(extra_vars, ensure_ascii=False)]
        if verbosity > 0:
            cmd += ["-" + "v" * min(int(verbosity), 4)]
        cmd.append(str(final_playbook_path))

        log_file = (
            self.logs_dir
            / f"{final_playbook_path.stem}_{started_at.strftime('%Y%m%d_%H%M%S')}.log"
        )
        result.log_path = str(log_file)

        if not self.is_ansible_available():
            result.success = False
            result.finished_at = utcnow()
            result.error_message = (
                "ansible-playbook nao esta instalado ou nao esta no PATH. "
                "Instale o Ansible no servidor para habilitar a execucao de Playbooks."
            )
            logger.warning("ansible.not_available playbook=%s", playbook_ref)
            self._write_log(log_file, result)
            return result

        # Streaming (Popen) em vez de subprocess.run bloqueante: uma sincronização
        # com várias ferramentas pode levar 20+ minutos, e só saber o resultado
        # no final deixava a UI travada numa etapa genérica o tempo todo. Lendo
        # linha a linha conseguimos chamar `on_task` no exato momento em que o
        # Ansible começa cada TASK, refletindo o progresso real.
        stdout_lines: list[str] = []
        stderr_lines: list[str] = []

        def _handle_stdout_line(line: str) -> None:
            if on_task is None:
                return
            match = _TASK_LINE_RE.match(line)
            if match:
                on_task(match.group(1).strip())

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
        except Exception as exc:
            result.finished_at = utcnow()
            result.success = False
            result.error_message = f"Falha ao executar subprocesso: {exc}"
            self._write_log(log_file, result)
            logger.exception("ansible.subprocess.failed playbook=%s", playbook_ref)
            return result

        stdout_thread = threading.Thread(
            target=_stream_pipe_lines,
            args=(proc.stdout, stdout_lines, _handle_stdout_line),
            daemon=True,
        )
        stderr_thread = threading.Thread(
            target=_stream_pipe_lines,
            args=(proc.stderr, stderr_lines, None),
            daemon=True,
        )
        stdout_thread.start()
        stderr_thread.start()

        timed_out = False
        try:
            exit_code = proc.wait(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            timed_out = True
            proc.kill()
            exit_code = proc.wait()
        stdout_thread.join(timeout=10)
        stderr_thread.join(timeout=10)

        result.exit_code = exit_code
        result.stdout = stdout_lines
        result.stderr = stderr_lines
        result.finished_at = utcnow()
        if timed_out:
            result.success = False
            result.error_message = f"Tempo limite excedido ({timeout_seconds}s)."
            logger.warning("ansible.timeout playbook=%s", playbook_ref)
        else:
            result.success = exit_code == 0
        self._write_log(log_file, result)
        level = logging.INFO if result.success else logging.WARNING
        logger.log(
            level,
            "ansible.playbook.done playbook=%s success=%s exit_code=%s log=%s",
            playbook_ref,
            result.success,
            result.exit_code,
            log_file,
        )
        return result

    def _resolve_playbook_path(self, playbook_name: str) -> Path:
        if "/" in playbook_name or "\\" in playbook_name:
            raise ValueError("Nome de playbook nao pode conter caminhos.")
        if ".." in playbook_name:
            raise ValueError("Nome de playbook invalido.")
        candidate = self.playbooks_dir / playbook_name
        if candidate.exists():
            return candidate
        candidate_with_ext = self.playbooks_dir / f"{playbook_name}.yml"
        if candidate_with_ext.exists():
            return candidate_with_ext
        candidate_yaml = self.playbooks_dir / f"{playbook_name}.yaml"
        if candidate_yaml.exists():
            return candidate_yaml
        raise ValueError(
            f"Playbook nao encontrado em: {self.playbooks_dir} / {playbook_name}"
        )

    def _write_log(self, log_file: Path, result: AnsibleRunResult) -> None:
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        try:
            lines: list[str] = []
            lines.append(f"# Ansible Run: {Path(result.playbook).name}")
            lines.append(f"started_at={result.started_at.isoformat()}")
            lines.append(f"inventory={result.inventory}")
            lines.append(f"success={result.success}")
            if result.exit_code is not None:
                lines.append(f"exit_code={result.exit_code}")
            if result.error_message:
                lines.append(f"error={result.error_message}")
            lines.append("")
            lines.append("=== STDOUT ===")
            lines.extend(result.stdout)
            lines.append("")
            lines.append("=== STDERR ===")
            lines.extend(result.stderr)
            log_file.write_text("\n".join(lines), encoding="utf-8")
        except Exception:
            logger.exception("ansible.log.write.failed file=%s", log_file)


def run_playbook(
    playbook_name: str,
    *,
    limit: str | None = None,
    extra_vars: dict[str, Any] | None = None,
    tags: list[str] | None = None,
) -> AnsibleRunResult:
    runner = AnsibleRunner()
    return runner.run_playbook(
        playbook_name,
        limit=limit,
        extra_vars=extra_vars,
        tags=tags,
    )
