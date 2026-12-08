from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Sequence
from uuid import uuid4

from app.playbook_tools.repository import FixedToolError
from app.playbook_tools.schemas import (
    EnvVarScope,
    InstallMethod,
    PlaybookToolResponse,
)

logger = logging.getLogger(__name__)

_CHOCO_EXE_DEFAULT = r"C:\ProgramData\chocolatey\bin\choco.exe"
_CHOCO_LIB_DIR = r"C:\ProgramData\chocolatey\lib"
_SYNC_TEMP_DIR = r"C:\Temp\SyncLab"



def _var_suffix(name: str) -> str:
    """Sufixo seguro para nomes de variável do Ansible (register).

    Slugs como 'visual-studio-code' ou '7-zip' têm hífen, e o Ansible só aceita
    letras, números e '_' em nomes de variável; o playbook inteiro é rejeitado.
    """
    return re.sub(r"[^0-9A-Za-z_]", "_", name or "")

def _choco_lib_path(tool: PlaybookToolResponse) -> str:
    """Pasta que o Chocolatey cria para cada pacote instalado.

    É a prova de instalação que NÃO depende de acertar o caminho do executável.
    Ferramentas resolvidas pelo Mini Agent têm o `binary_path` deduzido por
    convenção; sem esta checagem, um pacote instalado com sucesso era relatado
    como "NAO ENCONTRADO" na validação final só porque o .exe ficou em outra
    pasta.
    """
    pkg = (tool.package_name or tool.name or "").strip()
    return f"{_CHOCO_LIB_DIR}\\{pkg}"


# ---------------------------------------------------------------- exceptions


class PlaybookGenerationError(Exception):
    """Levantado quando o playbook tem um problema bloqueante (lista vazia,
    chocolatey não fixado na posição 0, etc)."""


@dataclass
class PlaybookWarning:
    level: str
    message: str
    tool_id: Optional[str] = None
    tool_name: Optional[str] = None


@dataclass
class RenderedPlaybook:
    yaml_text: str
    total_tasks: int
    tools_included: List[str]
    warnings: List[PlaybookWarning] = field(default_factory=list)
    generated_at: datetime = field(default_factory=datetime.utcnow)


# ---------------------------------------------------------------- helpers YAML (escapamento + indentação)


def _yaml_quote(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    s = str(value)
    if s == "":
        return "''"
    needs_quote = False
    special = ": #*-!?&*|>%@`,[]{}=!\"'\\\n\r\t"
    if s[0] in " \t" or s[-1] in " \t":
        needs_quote = True
    for ch in s:
        if ch in special:
            needs_quote = True
            break
    if s.lower() in {"true", "false", "yes", "no", "on", "off", "null", "none", "~"}:
        needs_quote = True
    if not needs_quote:
        try:
            float(s)
            needs_quote = True
        except ValueError:
            pass
    if not needs_quote:
        return s
    if "\n" in s or "\r" in s:
        indented = "\n".join("  " + ln for ln in s.splitlines())
        return "|\n" + indented
    escaped = s.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _yml_key_value(key: str, value: object, indent: int = 2) -> str:
    prefix = " " * indent
    return f"{prefix}{key}: {_yaml_quote(value)}"


def _task_name(text: str, indent: int = 4) -> str:
    """Helper para gerar '- name: <quoted>' escapando caracteres YAML especiais.

    Níveis comuns de indentação:
      - 4 = task no nível raiz do play ("    - name: ...")
      - 6 = task dentro de block/rescue ("      - name: ...")
    """
    prefix = " " * indent
    return f"{prefix}- name: {_yaml_quote(text)}"


def _to_pkg_filename(url: str) -> str:
    if not url:
        return "package"
    last_slash = max(url.rfind("/"), url.rfind("\\"))
    name = url[last_slash + 1 :] if last_slash != -1 else url
    q = name.find("?")
    if q != -1:
        name = name[:q]
    name = name or "package"
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")
    cleaned = "".join(c if c in allowed else "_" for c in name)
    return cleaned.strip("_") or "package"


def _tool_pkg_filename(tool: PlaybookToolResponse, ext: str) -> str:
    """Nome do arquivo baixado, SEMPRE com a extensão do método.

    Links como https://code.visualstudio.com/sha/download?build=stable&os=win32-x64
    não terminam em .exe: o arquivo ficava salvo como "download", sem extensão,
    e o win_package falhava com CreateProcess "arquivo não encontrado".
    """
    name = _to_pkg_filename(tool.download_url)
    if not name.lower().endswith(ext):
        name = f"{_var_suffix(tool.name) or 'package'}{ext}"
    return name


def _ensure_fixed_chocolatey_in_place(tools: Sequence[PlaybookToolResponse]) -> None:
    if not tools:
        raise PlaybookGenerationError(
            "Nenhuma ferramenta ativa para sincronizar. Ative pelo menos a Chocolatey."
        )
    first = tools[0]
    if first.name != "chocolatey" or not first.fixed or first.order != 0:
        raise PlaybookGenerationError(
            "A Chocolatey deve ser a primeira ferramenta (fixed=true, order=0). "
            "Use Resetar Padrão se precisar restaurar."
        )


def _collect_enabled(tools: Sequence[PlaybookToolResponse]) -> List[PlaybookToolResponse]:
    return [t for t in tools if t.enabled and not t.resolving]


# ---------------------------------------------------------------- tasks template builders


def _task_ping_all(lines: List[str]) -> None:
    lines.append(_task_name("01. Validar conectividade Windows via win_ping (WinRM/PSRP)"))
    lines.append("      ansible.windows.win_ping:")
    lines.append("      when: ansible_connection in ['winrm', 'psrp']")
    lines.append("")
    lines.append(_task_name("01. Validar conectividade Windows via PowerShell (SSH)"))
    lines.append('      ansible.builtin.raw: Write-Output "synclab-ping-ok"')
    lines.append("      register: _synclab_ping")
    lines.append("      changed_when: false")
    lines.append("      failed_when: >")
    lines.append("        ('synclab-ping-ok' not in (_synclab_ping.stdout or ''))")
    lines.append("        and ('synclab-ping-ok' not in (_synclab_ping.stderr or ''))")
    lines.append("      when: ansible_connection == 'ssh'")
    lines.append("")


def _task_temp_dir(lines: List[str]) -> None:
    lines.append(_task_name(f"02. Garantir diretório temporário SyncLab ({_SYNC_TEMP_DIR})"))
    lines.append("      ansible.windows.win_file:")
    _yml_key_value_append(lines, "path", _SYNC_TEMP_DIR, indent=8)
    lines.append("        state: directory")
    lines.append("")


def _yml_key_value_append(lines: List[str], key: str, value: object, indent: int = 6) -> None:
    lines.append(_yml_key_value(key, value, indent=indent))


def _task_install_chocolatey(lines: List[str], tool: PlaybookToolResponse) -> None:
    choco = tool.binary_path or _CHOCO_EXE_DEFAULT
    ps1_url = tool.download_url or "https://community.chocolatey.org/install.ps1"
    offline_zip = (
        "https://github.com/chocolatey/choco/releases/download/2.3.0/chocolatey.v2.3.0.zip"
    )
    lines.append(_task_name("03. Instalar Chocolatey (gerenciador de pacotes)"))
    lines.append("      ansible.windows.win_shell: |")
    lines.append("        $ErrorActionPreference = 'Continue'")
    lines.append(f"        $choco = {_yaml_quote(choco)}")
    lines.append("        if (Test-Path $choco) { Write-Output 'chocolatey_jah_instalado'; exit 0 }")
    lines.append(
        "        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 3072"
    )
    lines.append("        $installPs1 = 'C:\\Temp\\SyncLab\\chocolatey-install.ps1'")
    lines.append("        try {")
    lines.append(
        f"          Invoke-WebRequest -UseBasicParsing -Uri {_yaml_quote(ps1_url)} -OutFile $installPs1 -TimeoutSec 300 -ErrorAction Stop"
    )
    lines.append("        } catch {")
    lines.append(
        '          Write-Output "choco_download_fallback_offline_installer_err=$($_.Exception.Message)"'
    )
    lines.append("          try {")
    lines.append(f"            $offline = {_yaml_quote(offline_zip)}")
    lines.append("            $zip = 'C:\\Temp\\SyncLab\\choco-offline.zip'")
    lines.append(
        "            Invoke-WebRequest -UseBasicParsing -Uri $offline -OutFile $zip -TimeoutSec 600 -ErrorAction Stop"
    )
    lines.append("            $dst = 'C:\\ProgramData\\chocolatey'")
    lines.append(
        "            New-Item -ItemType Directory -Path $dst -Force -ErrorAction SilentlyContinue | Out-Null"
    )
    lines.append(
        "            Expand-Archive -LiteralPath $zip -DestinationPath $dst -Force -ErrorAction Stop"
    )
    lines.append(
        "            if (Test-Path (Join-Path $dst 'bin\\choco.exe')) {"
    )
    lines.append(
        "              & (Join-Path $dst 'bin\\RefreshEnv.cmd') 2>$null | Out-Null"
    )
    lines.append(
        "              Write-Output 'chocolatey_instalado_offline_com_sucesso'"
    )
    lines.append("              exit 0")
    lines.append("            }")
    lines.append("          } catch {")
    lines.append('            Write-Output "choco_offline_err=$($_.Exception.Message)"')
    lines.append("          }")
    lines.append("          exit 0")
    lines.append("        }")
    lines.append("        $env:ChocolateyInstall = 'C:\\ProgramData\\chocolatey'")
    lines.append("        try {")
    lines.append(
        "          & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installPs1 2>&1 | ForEach-Object { Write-Output $_ }"
    )
    lines.append("        } catch {")
    lines.append('          Write-Output "choco_install_script_err=$($_.Exception.Message)"')
    lines.append("        }")
    lines.append("        exit 0")
    lines.append("      args:")
    _yml_key_value_append(lines, "creates", choco, indent=8)
    lines.append("      register: synclab_choco_install")
    lines.append("      ignore_errors: true")
    lines.append("      failed_when: false")
    lines.append("")
    lines.append(_task_name("03.1 Path máquina com binário Chocolatey"))
    lines.append("      ansible.windows.win_path:")
    lines.append("        elements:")
    lines.append("          - C:\\ProgramData\\chocolatey\\bin")
    lines.append("        scope: machine")
    lines.append("        state: present")
    lines.append("      ignore_errors: true")
    lines.append("      register: synclab_choco_path")
    lines.append("      failed_when: false")
    lines.append("")


def _task_download(lines: List[str], tool: PlaybookToolResponse, filename: str) -> str:
    dest = f"{_SYNC_TEMP_DIR}\\{filename}"
    lines.append(
        _task_name(f"Download: {tool.display_name} ({tool.install_method.value})")
    )
    lines.append("      ansible.windows.win_get_url:")
    _yml_key_value_append(lines, "url", tool.download_url, indent=8)
    _yml_key_value_append(lines, "dest", dest, indent=8)
    lines.append("        force: false")
    lines.append("      register: synclab_download_" + _var_suffix(tool.name))
    lines.append("      ignore_errors: true")
    lines.append("      failed_when: false")
    lines.append("")
    return dest


def _task_install_choco_package(lines: List[str], tool: PlaybookToolResponse) -> None:
    pkg = tool.package_name or tool.name
    lib_dir = _choco_lib_path(tool)
    lines.append(
        _task_name(f"Instalar via Chocolatey: {tool.display_name} ({pkg})")
    )
    lines.append("      ansible.windows.win_shell: |")
    lines.append("        $ErrorActionPreference = 'Continue'")
    lines.append(f"        $choco = {_yaml_quote(_CHOCO_EXE_DEFAULT)}")
    lines.append(f"        $bin = {_yaml_quote(tool.binary_path)}")
    lines.append(f"        $libDir = {_yaml_quote(lib_dir)}")
    lines.append(
        "        if ((Test-Path $bin) -or (Test-Path $libDir)) { Write-Output 'tool_jah_instalado'; exit 0 }"
    )
    lines.append("        if (-not (Test-Path $choco)) {")
    lines.append("          Write-Output 'chocolatey_ausente_falhou_instala_anteriormente'")
    lines.append("          exit 0")
    lines.append("        }")
    lines.append(
        "        try { & $choco feature enable --name=allowGlobalConfirmation --no-color 2>&1 | ForEach-Object { Write-Output $_ } } catch {}"
    )
    lines.append("        try {")
    lines.append(
        f"          & $choco install {_yaml_quote(pkg)} -y --no-progress --limit-output --timeout 2400 --ignore-checksums --accept-license 2>&1 | ForEach-Object {{ Write-Output $_ }}"
    )
    lines.append("        } catch {")
    lines.append(
        f'          Write-Output "choco_install_{tool.name}_err=$($_.Exception.Message)"'
    )
    lines.append("        }")
    lines.append("        exit 0")
    lines.append("      args:")
    # `creates` na pasta lib do pacote (e não no binary_path, que pode ser um
    # palpite): garante idempotência real entre sincronizações.
    _yml_key_value_append(lines, "creates", lib_dir, indent=8)
    lines.append("      register: synclab_choco_" + _var_suffix(tool.name))
    lines.append("      ignore_errors: true")
    lines.append("      failed_when: false")
    lines.append("")


def _task_install_zip(lines: List[str], tool: PlaybookToolResponse) -> None:
    if not tool.download_url or not tool.install_path:
        return
    filename = _tool_pkg_filename(tool, ".zip")
    dest = _task_download(lines, tool, filename)
    lines.append(
        _task_name(f"Extrair ZIP: {tool.display_name} -> {tool.install_path}")
    )
    lines.append("      ansible.windows.win_shell: |")
    lines.append("        $ErrorActionPreference = 'Continue'")
    lines.append(f"        $zip = {_yaml_quote(dest)}")
    lines.append(f"        $dst = {_yaml_quote(tool.install_path)}")
    lines.append(f"        $bin = {_yaml_quote(tool.binary_path)}")
    lines.append("        if (Test-Path $bin) { Write-Output 'zip_jah_extraido'; exit 0 }")
    lines.append("        try {")
    lines.append("          if (-not (Test-Path $zip)) {")
    lines.append(
        "            Write-Output 'zip_ausente_provalvelmente_download_falhou'; exit 1"
    )
    lines.append("          }")
    lines.append(
        "          New-Item -ItemType Directory -Path $dst -Force -ErrorAction SilentlyContinue | Out-Null"
    )
    lines.append(
        "          Expand-Archive -LiteralPath $zip -DestinationPath $dst -Force -ErrorAction Stop"
    )
    lines.append("        } catch {")
    lines.append(
        f'          Write-Output "zip_extract_{tool.name}_err=$($_.Exception.Message)"'
    )
    lines.append("          exit 1")
    lines.append("        }")
    lines.append("        exit 0")
    lines.append("      args:")
    _yml_key_value_append(lines, "creates", tool.binary_path, indent=8)
    lines.append("      register: synclab_zip_" + _var_suffix(tool.name))
    lines.append("      ignore_errors: true")
    lines.append("      failed_when: false")
    lines.append("")


def _task_install_msi(lines: List[str], tool: PlaybookToolResponse) -> None:
    if not tool.download_url:
        return
    filename = _tool_pkg_filename(tool, ".msi")
    dest = _task_download(lines, tool, filename)
    lines.append(
        _task_name(f"Instalar MSI: {tool.display_name}")
    )
    lines.append("      ansible.windows.win_package:")
    _yml_key_value_append(lines, "path", dest, indent=8)
    lines.append("        arguments: /qn /norestart ALLUSERS=1")
    lines.append("        state: present")
    lines.append("      register: synclab_msi_" + _var_suffix(tool.name))
    lines.append("      ignore_errors: true")
    lines.append("      failed_when: false")
    lines.append("")


def _task_install_exe(lines: List[str], tool: PlaybookToolResponse) -> None:
    if not tool.download_url:
        return
    filename = _tool_pkg_filename(tool, ".exe")
    dest = _task_download(lines, tool, filename)
    lines.append(
        _task_name(f"Instalar EXE: {tool.display_name}")
    )
    lines.append("      ansible.windows.win_package:")
    _yml_key_value_append(lines, "path", dest, indent=8)
    # /MERGETASKS=!runcode: o instalador do VS Code (Inno Setup) abre o editor
    # ao terminar mesmo em /VERYSILENT; com wait_for_children a task ficava
    # esperando o editor fechar para sempre. Outros instaladores ignoram.
    lines.append("        arguments: /S /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /MERGETASKS=!runcode")
    lines.append("        wait_for_children: true")
    lines.append("        state: present")
    lines.append("      register: synclab_exe_" + _var_suffix(tool.name))
    lines.append("      ignore_errors: true")
    lines.append("      failed_when: false")
    lines.append("")


_PUBLIC_DESKTOP = r"C:\Users\Public\Desktop"
_INVALID_FILENAME_CHARS = set('<>:"/\\|?*')


def _shortcut_filename(display_name: str) -> str:
    """Nome de arquivo seguro pro atalho (.lnk) — remove caracteres que o
    Windows não aceita em nome de arquivo."""
    cleaned = "".join(ch for ch in display_name if ch not in _INVALID_FILENAME_CHARS).strip()
    cleaned = cleaned or "App"
    return cleaned[:100].rstrip() or "App"


def _task_create_shortcut(lines: List[str], tool: PlaybookToolResponse) -> None:
    """Cria um atalho em C:\\Users\\Public\\Desktop (visível pra qualquer usuário
    que faça login na máquina) — SÓ depois de confirmar que o binário existe.

    Instalações silenciosas via Chocolatey/MSI/EXE não criam nenhum atalho por
    padrão: o programa fica instalado mas "escondido" (só acessível digitando
    o caminho completo). `tool.create_shortcut` controla isso por ferramenta
    (desligado por padrão para utilitários de linha de comando, como o
    Chocolatey ou o Java, onde um atalho só abriria e fecharia um console).
    """
    if not tool.create_shortcut:
        return
    shortcut_path = f"{_PUBLIC_DESKTOP}\\{_shortcut_filename(tool.display_name)}.lnk"
    stat_reg = f"synclab_shortcut_stat_{_var_suffix(tool.name)}"
    lines.append(_task_name(f"Verificar binário para atalho: {tool.display_name}"))
    lines.append("      ansible.windows.win_stat:")
    _yml_key_value_append(lines, "path", tool.binary_path, indent=8)
    lines.append(f"      register: {stat_reg}")
    lines.append("      ignore_errors: true")
    lines.append("      failed_when: false")
    lines.append("")
    lines.append(_task_name(f"Atalho na Área de Trabalho: {tool.display_name}"))
    lines.append("      community.windows.win_shortcut:")
    _yml_key_value_append(lines, "src", tool.binary_path, indent=8)
    _yml_key_value_append(lines, "dest", shortcut_path, indent=8)
    _yml_key_value_append(lines, "description", tool.display_name, indent=8)
    lines.append(f"      when: {stat_reg}.stat.exists | default(false)")
    lines.append("      register: synclab_shortcut_" + _var_suffix(tool.name))
    lines.append("      ignore_errors: true")
    lines.append("      failed_when: false")
    lines.append("")


def _task_env_vars(lines: List[str], tool: PlaybookToolResponse) -> None:
    if not tool.env_vars:
        return
    for idx, env in enumerate(tool.env_vars):
        tag = f"{_var_suffix(tool.name)}_env{idx}"
        if env.add_to_path:
            lines.append(
                _task_name(f"Env PATH [{env.name}] - {tool.display_name}")
            )
            lines.append("      ansible.windows.win_path:")
            lines.append("        elements:")
            lines.append(f"          - {env.value}")
            lines.append(
                "        scope: "
                + ("machine" if env.scope == EnvVarScope.MACHINE else "user")
            )
            lines.append("        state: present")
            lines.append("      register: synclab_path_" + tag)
            lines.append("      ignore_errors: true")
            lines.append("      failed_when: false")
            lines.append("")
        else:
            lines.append(
                _task_name(f"Env Var [{env.name}] = {env.value}")
            )
            lines.append("      ansible.windows.win_environment:")
            _yml_key_value_append(lines, "name", env.name, indent=8)
            _yml_key_value_append(lines, "value", env.value, indent=8)
            lines.append(
                "        level: "
                + ("machine" if env.scope == EnvVarScope.MACHINE else "user")
            )
            lines.append("        state: present")
            lines.append("      register: synclab_env_" + tag)
            lines.append("      ignore_errors: true")
            lines.append("      failed_when: false")
            lines.append("")


def _task_validation_block(
    lines: List[str], enabled: List[PlaybookToolResponse]
) -> None:
    lines.append(_task_name("Validação final - softwares instalados (caminhos completos, sem PATH)"))
    lines.append("      ansible.windows.win_shell: |")
    lines.append("        $ErrorActionPreference = 'Continue'")
    lines.append("        function Show-Version($label, $paths, $cmd) {")
    lines.append("          foreach ($p in $paths) {")
    lines.append("            if (Test-Path $p) {")
    lines.append(
        "              if ($cmd) { & $p @cmd 2>&1 | Select-Object -First 2 | ForEach-Object { Write-Output \"[$label] $_\" } }"
    )
    lines.append(
        '              else { Write-Output "[$label] encontrado em $p" }'
    )
    lines.append("              return")
    lines.append("            }")
    lines.append("          }")
    lines.append('          Write-Output "[$label] NAO ENCONTRADO"')
    lines.append("        }")
    lines.append(f"        $chocoP = {_yaml_quote(_CHOCO_EXE_DEFAULT)}")
    lines.append("        Show-Version 'Chocolatey' @($chocoP) @('--version')")
    for t in enabled[1:]:
        label = t.display_name.replace("'", "").replace('"', "")
        # Para pacotes Chocolatey aceitamos a pasta lib como prova alternativa de
        # instalação: o binary_path de ferramentas resolvidas automaticamente é
        # deduzido por convenção e pode apontar para outro lugar.
        paths = [_yaml_quote(t.binary_path)]
        if t.install_method == InstallMethod.CHOCOLATEY and not t.fixed:
            paths.append(_yaml_quote(_choco_lib_path(t)))
        lines.append(
            f"        Show-Version {_yaml_quote(label)} @({', '.join(paths)}) @()"
        )
    for t in enabled:
        if not t.env_vars:
            continue
        for env in t.env_vars:
            if env.add_to_path:
                continue
            # Literais PowerShell entre aspas simples: sem aspas o script inteiro
            # dá erro de parse e a validação não imprime nada (tudo "unknown").
            ps_name = "'" + env.name.replace("'", "''") + "'"
            ps_scope = "'" + env.scope.value.replace("'", "''") + "'"
            var = f"$ev_{_var_suffix(t.name)}_{_var_suffix(env.name)}"
            lines.append(
                f"        {var} = [Environment]::GetEnvironmentVariable({ps_name}, {ps_scope})"
            )
            lines.append(
                f'        if ({var}) {{ Write-Output "[Env {env.name}] {env.scope.value}=$({var})" }} else {{ Write-Output "[Env {env.name}] NAO DEFINIDO" }}'
            )
    lines.append("        exit 0")
    lines.append("      register: synclab_validation")
    lines.append("      ignore_errors: true")
    lines.append("      failed_when: false")
    lines.append("")


# ---------------------------------------------------------------- generator


class DynamicPlaybookGenerator:
    """Gera YAML dinâmico e grava em disco (para SyncService) ou só em memória
    (para endpoint /preview-yaml)."""

    def __init__(self, playbooks_dir: Optional[Path] = None) -> None:
        if playbooks_dir is None:
            from app.ansible.runner import DEFAULT_PLAYBOOKS_DIR

            self.playbooks_dir = Path(DEFAULT_PLAYBOOKS_DIR)
        else:
            self.playbooks_dir = Path(playbooks_dir)

    def render_yaml_only(
        self, tools: Sequence[PlaybookToolResponse]
    ) -> RenderedPlaybook:
        enabled = _collect_enabled(tools)
        sorted_tools = sorted(enabled, key=lambda t: t.order)
        _ensure_fixed_chocolatey_in_place(sorted_tools)

        warnings: List[PlaybookWarning] = []
        for t in enabled:
            if t.resolving:
                warnings.append(
                    PlaybookWarning(
                        level="warn",
                        message=(
                            f"Ferramenta '{t.display_name}' ainda está sendo resolvida "
                            f"(Mini Agent não terminou). Excluída da sincronização."
                        ),
                        tool_id=t.id,
                        tool_name=t.name,
                    )
                )
            if not t.binary_path:
                raise PlaybookGenerationError(
                    f"Ferramenta '{t.display_name}' não tem binary_path. Edite e cadastre."
                )
            if t.install_method == InstallMethod.CHOCOLATEY and not t.package_name:
                raise PlaybookGenerationError(
                    f"Ferramenta '{t.display_name}' tem install_method=chocolatey mas sem package_name."
                )
            if t.install_method in {InstallMethod.ZIP, InstallMethod.MSI, InstallMethod.EXE} and (
                not t.download_url or not t.install_path
            ):
                raise PlaybookGenerationError(
                    f"Ferramenta '{t.display_name}' ({t.install_method.value}) precisa de "
                    "download_url + install_path."
                )
        tools_in_sync = sorted_tools

        total_tasks = 0
        lines: List[str] = []
        lines.append("---")
        # _yaml_quote garante que não teremos caracteres YAML perigosos no nome.
        lines.append(f"- name: {_yaml_quote('SyncLab - Playbook Dinâmico (gerado automaticamente)')}")
        lines.append("  hosts: all")
        lines.append("  gather_facts: false")
        lines.append("  tasks:")

        _task_ping_all(lines)
        total_tasks += 2
        _task_temp_dir(lines)
        total_tasks += 1

        included: List[str] = []
        for t in tools_in_sync:
            included.append(t.display_name)
            if t.name == "chocolatey" and t.fixed:
                _task_install_chocolatey(lines, t)
                total_tasks += 2
            elif t.install_method == InstallMethod.CHOCOLATEY:
                _task_install_choco_package(lines, t)
                total_tasks += 1
            elif t.install_method == InstallMethod.ZIP:
                _task_install_zip(lines, t)
                total_tasks += 2
            elif t.install_method == InstallMethod.MSI:
                _task_install_msi(lines, t)
                total_tasks += 2
            elif t.install_method == InstallMethod.EXE:
                _task_install_exe(lines, t)
                total_tasks += 2
            else:  # pragma: no cover - enum
                raise PlaybookGenerationError(
                    f"InstallMethod desconhecido em {t.name}: {t.install_method}"
                )
            _task_env_vars(lines, t)
            total_tasks += len(t.env_vars or [])
            if t.create_shortcut:
                _task_create_shortcut(lines, t)
                total_tasks += 2

        _task_validation_block(lines, tools_in_sync)
        total_tasks += 1

        yaml_text = "\n".join(lines) + "\n"
        return RenderedPlaybook(
            yaml_text=yaml_text,
            total_tasks=total_tasks,
            tools_included=included,
            warnings=warnings,
        )

    def generate_and_save(
        self,
        user_id: int,
        tools: Sequence[PlaybookToolResponse],
        *,
        suffix: Optional[str] = None,
    ) -> Path:
        rendered = self.render_yaml_only(tools)
        self.playbooks_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        safe_suffix = (suffix or uuid4().hex[:8]).replace(" ", "_")
        filename = f"user_{user_id}_{safe_suffix}_{ts}.yml"
        path = self.playbooks_dir / filename
        path.write_text(rendered.yaml_text, encoding="utf-8")
        logger.info(
            "playbook.generated user=%s tasks=%s tools=%s path=%s",
            user_id,
            rendered.total_tasks,
            len(rendered.tools_included),
            path,
        )
        return path


def get_dynamic_playbook_generator() -> DynamicPlaybookGenerator:
    return DynamicPlaybookGenerator()


__all__ = [
    "DynamicPlaybookGenerator",
    "RenderedPlaybook",
    "PlaybookWarning",
    "PlaybookGenerationError",
    "get_dynamic_playbook_generator",
]
