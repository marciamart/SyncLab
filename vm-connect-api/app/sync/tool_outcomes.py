"""Extrai o resultado REAL de cada ferramenta a partir do stdout do Ansible.

Por que isto existe: toda task de instalação no playbook gerado
(`app/playbook_tools/generator.py`) tem `ignore_errors: true` e
`failed_when: false` — de propósito, para uma ferramenta que falha não
derrubar a sincronização inteira. Isso também significa que `ansible-playbook`
quase sempre retorna exit code 0 mesmo quando uma instalação falhou de verdade
(ex: o instalador do Chocolatey rodou e devolveu erro). O único lugar onde a
verdade aparece é na task final "Validação final" (`Show-Version` faz um
`Test-Path` real em cada ferramenta) e nas mensagens `Write-Output` que cada
task de instalação deixa no próprio stdout.

Este módulo lê esse stdout (já capturado por completo pelo runner) e devolve,
por ferramenta, um veredito: instalada agora, já estava instalada, ou falhou
— com o motivo, quando disponível.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Iterable, Literal, Optional, Sequence

ToolOutcomeStatus = Literal["installed", "already_installed", "failed", "unknown"]

# Marcadores que os scripts PowerShell do generator.py deixam no próprio stdout
# (ver app/playbook_tools/generator.py _task_install_*). Servem para distinguir
# "instalei agora" de "já estava lá" quando a task NÃO relata `changed=false`
# de forma confiável (win_shell sempre reporta changed=true, mesmo em no-op).
_ALREADY_INSTALLED_MARKERS = (
    "tool_jah_instalado",
    "zip_jah_extraido",
    "chocolatey_jah_instalado",
)
_ERROR_MARKER_RE = re.compile(
    r"(?:choco_install_\w+_err|zip_extract_\w+_err|choco_download_fallback_offline_installer_err|"
    r"choco_offline_err|choco_install_script_err)=(.+)"
)
_CHOCO_MISSING_MARKER = "chocolatey_ausente_falhou_instala_anteriormente"

_VALIDATION_TASK_NAME = (
    "Validação final - softwares instalados (caminhos completos, sem PATH)"
)


@dataclass
class ToolOutcome:
    name: str
    display_name: str
    status: ToolOutcomeStatus
    message: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "display_name": self.display_name,
            "status": self.status,
            "message": self.message,
        }


def _install_task_name(tool) -> Optional[str]:
    """Recria o MESMO nome de task que `generator.py` gera para esta
    ferramenta, para conseguirmos localizar o bloco de resultado certo."""
    method = getattr(tool.install_method, "value", tool.install_method)
    if tool.name == "chocolatey" and tool.fixed:
        return "03. Instalar Chocolatey (gerenciador de pacotes)"
    if method == "chocolatey":
        pkg = tool.package_name or tool.name
        return f"Instalar via Chocolatey: {tool.display_name} ({pkg})"
    if method == "zip":
        return f"Extrair ZIP: {tool.display_name} -> {tool.install_path}"
    if method == "msi":
        return f"Instalar MSI: {tool.display_name}"
    if method == "exe":
        return f"Instalar EXE: {tool.display_name}"
    return None


def _validation_label(tool) -> str:
    """Mesmo saneamento de label usado em `_task_validation_block`."""
    return tool.display_name.replace("'", "").replace('"', "")


def _find_task_result_json(all_std: str, task_name: str) -> Optional[dict]:
    """Localiza o bloco `TASK [<task_name>] ****` e devolve o JSON do
    resultado logo abaixo (formato do Ansible com verbosity >= 1:
    `changed: [host] => {...}` / `skipping: [host] => {...}` / etc, tudo em
    uma única linha — o JSON não quebra linha, os \\n internos já vêm
    escapados pelo próprio Ansible)."""
    pattern = re.compile(
        r"^TASK\s*\[" + re.escape(task_name) + r"\]\s*\*+\s*$\r?\n+(.+)$",
        re.MULTILINE,
    )
    match = pattern.search(all_std)
    if not match:
        return None
    result_line = match.group(1)
    json_match = re.search(r"=>\s*(\{.*\})\s*$", result_line)
    if not json_match:
        return None
    try:
        return json.loads(json_match.group(1))
    except Exception:
        return None


def _parse_validation_block(all_std: str) -> dict[str, bool]:
    """Devolve {label: encontrado?} lendo a task de validação final — é a
    única fonte que faz um `Test-Path` de verdade depois de tudo instalado."""
    data = _find_task_result_json(all_std, _VALIDATION_TASK_NAME)
    if not data:
        return {}
    lines = data.get("stdout_lines") or (data.get("stdout") or "").splitlines()
    found: dict[str, bool] = {}
    for line in lines:
        m = re.match(r"^\[(.+?)\]\s+(.*)$", (line or "").strip())
        if not m:
            continue
        label, rest = m.group(1), m.group(2).strip()
        found[label] = not rest.upper().startswith("NAO ENCONTRADO")
    return found


def _install_task_diagnosis(data: Optional[dict]) -> tuple[bool, Optional[str]]:
    """A partir do JSON de resultado da task de instalação, devolve
    (parece_ja_instalado, motivo_de_erro_se_houver)."""
    if not data:
        return False, None
    text_parts = [str(data.get("msg") or "")]
    stdout_val = data.get("stdout")
    if isinstance(stdout_val, str):
        text_parts.append(stdout_val)
    stdout_lines = data.get("stdout_lines")
    if isinstance(stdout_lines, list):
        text_parts.extend(str(x) for x in stdout_lines)
    blob = "\n".join(text_parts)

    already = any(marker in blob for marker in _ALREADY_INSTALLED_MARKERS)
    msg = str(data.get("msg") or "")
    if msg.startswith("skipped, since"):
        # `args.creates` do Ansible: o caminho já existia e a task nem chegou
        # a rodar — sinal mais forte de "já instalado" que existe, mais
        # confiável que os marcadores de texto acima.
        already = True

    error_reason: Optional[str] = None
    err_match = _ERROR_MARKER_RE.search(blob)
    if err_match:
        error_reason = err_match.group(1).strip()[:300]
    elif _CHOCO_MISSING_MARKER in blob:
        error_reason = (
            "O Chocolatey não foi instalado com sucesso, então esta ferramenta "
            "nunca chegou a ser tentada."
        )
    else:
        # Chocolatey imprime a própria seção "Failures" quando um pacote falha.
        fail_match = re.search(
            r"^\s*-\s+.+\(exited \d+\).*$", blob, re.MULTILINE
        )
        if fail_match:
            error_reason = fail_match.group(0).strip()[:300]
    return already, error_reason


def parse_tool_outcomes(
    stdout_lines: Sequence[str], tools: Iterable
) -> list[ToolOutcome]:
    """Constrói o veredito por ferramenta a partir do stdout completo do
    Ansible. `tools` é a lista de PlaybookToolResponse habilitadas que foi
    usada para gerar o playbook desta sincronização (mesma ordem/conteúdo).

    Nunca levanta exceção: uma ferramenta que não dá pra analisar volta como
    "unknown" em vez de quebrar o relatório inteiro.
    """
    all_std = "\n".join(stdout_lines or [])
    validation = _parse_validation_block(all_std)

    outcomes: list[ToolOutcome] = []
    for tool in tools:
        try:
            label = _validation_label(tool)
            task_name = _install_task_name(tool)
            install_data = (
                _find_task_result_json(all_std, task_name) if task_name else None
            )
            already, error_reason = _install_task_diagnosis(install_data)

            found = validation.get(label)
            if found is True:
                status: ToolOutcomeStatus = "already_installed" if already else "installed"
                outcomes.append(ToolOutcome(tool.name, tool.display_name, status))
            elif found is False:
                outcomes.append(
                    ToolOutcome(
                        tool.name,
                        tool.display_name,
                        "failed",
                        error_reason
                        or "A validação final não encontrou o executável esperado.",
                    )
                )
            else:
                # A sincronização não chegou até a task de validação (ex: parou
                # antes por perda de conexão) — não afirmamos nada sem prova.
                outcomes.append(
                    ToolOutcome(
                        tool.name,
                        tool.display_name,
                        "unknown",
                        "A sincronização não chegou à etapa de validação para esta ferramenta.",
                    )
                )
        except Exception:  # pragma: no cover - defensivo, nunca deve quebrar o relatório
            outcomes.append(
                ToolOutcome(
                    getattr(tool, "name", "?"),
                    getattr(tool, "display_name", "?"),
                    "unknown",
                    "Não foi possível analisar o resultado desta ferramenta.",
                )
            )
    return outcomes
