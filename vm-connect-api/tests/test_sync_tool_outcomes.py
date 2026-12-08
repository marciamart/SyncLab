"""Testes do parser de resultado por ferramenta (app/sync/tool_outcomes.py).

O caso `test_...blender_ok_postgresql_falha_no_log_real` usa uma sincronização
REAL capturada em 2026-09-10 (Chocolatey já instalado, Blender instalou com
sucesso, PostgreSQL falhou dentro do próprio instalador) como fixture — é o
caso que motivou esta funcionalidade: a UI reportava "sucesso" para essa
sincronização inteira mesmo com o PostgreSQL não instalado.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

from app.playbook_tools.schemas import InstallMethod, PlaybookToolResponse
from app.sync.tool_outcomes import parse_tool_outcomes

FIXTURE_PATH = (
    Path(__file__).resolve().parent / "data" / "sample_sync_stdout_2026-09-10.log"
)


def _now() -> datetime:
    return datetime.utcnow()


def _tool(
    name: str,
    display_name: str,
    *,
    package_name: Optional[str] = None,
    fixed: bool = False,
    install_method: InstallMethod = InstallMethod.CHOCOLATEY,
    binary_path: str = r"C:\dummy.exe",
    download_url: Optional[str] = None,
    install_path: Optional[str] = None,
    order: int = 0,
) -> PlaybookToolResponse:
    return PlaybookToolResponse(
        id=f"pt_{name}",
        user_id=1,
        name=name,
        display_name=display_name,
        description=None,
        version=None,
        install_method=install_method,
        package_name=package_name,
        download_url=download_url,
        install_path=install_path,
        binary_path=binary_path,
        enabled=True,
        order=order,
        fixed=fixed,
        resolving=False,
        sandbox_attempts=0,
        last_resolved_at=None,
        created_at=_now(),
        updated_at=_now(),
        env_vars=[],
    )


def _real_sync_stdout_lines() -> list[str]:
    return FIXTURE_PATH.read_text(encoding="utf-8").splitlines()


class TestParseToolOutcomesLogReal:
    """Sincronização real de 2026-09-10: Blender instalou, PostgreSQL falhou."""

    def _tools(self) -> list[PlaybookToolResponse]:
        return [
            _tool(
                "chocolatey",
                "Chocolatey",
                fixed=True,
                install_method=InstallMethod.EXE,
                binary_path=r"C:\ProgramData\chocolatey\bin\choco.exe",
                download_url="https://community.chocolatey.org/install.ps1",
                install_path=r"C:\ProgramData\chocolatey",
                order=0,
            ),
            _tool(
                "blender",
                "Blender 3D",
                package_name="blender",
                binary_path=r"C:\Program Files\Blender Foundation\Blender 4.2\blender.exe",
                order=1,
            ),
            _tool(
                "postgresql",
                "PostgreSQL",
                package_name="postgresql",
                binary_path=r"C:\ProgramData\chocolatey\bin\postgresql.exe",
                order=2,
            ),
        ]

    def test_chocolatey_ja_instalado_e_detectado_pelo_skip(self) -> None:
        outcomes = parse_tool_outcomes(_real_sync_stdout_lines(), self._tools())
        choco = next(o for o in outcomes if o.name == "chocolatey")
        assert choco.status in ("already_installed", "installed")

    def test_blender_instalado_com_sucesso(self) -> None:
        outcomes = parse_tool_outcomes(_real_sync_stdout_lines(), self._tools())
        blender = next(o for o in outcomes if o.name == "blender")
        assert blender.status == "installed", blender

    def test_postgresql_falhou_de_verdade(self) -> None:
        # Este é EXATAMENTE o caso que motivou o parser: o sync inteiro tinha
        # success=True/exit_code=0, mas o PostgreSQL não foi instalado.
        outcomes = parse_tool_outcomes(_real_sync_stdout_lines(), self._tools())
        pg = next(o for o in outcomes if o.name == "postgresql")
        assert pg.status == "failed", pg
        assert pg.message, "esperava uma mensagem explicando a falha"

    def test_nao_afirma_nada_sobre_ferramenta_fora_da_lista(self) -> None:
        tools = self._tools() + [
            _tool("inexistente", "Ferramenta Fantasma", package_name="fantasma", order=3)
        ]
        outcomes = parse_tool_outcomes(_real_sync_stdout_lines(), tools)
        fantasma = next(o for o in outcomes if o.name == "inexistente")
        assert fantasma.status == "unknown"


class TestParseToolOutcomesSintetico:
    def test_ja_instalado_via_marcador_de_texto(self) -> None:
        stdout = [
            "TASK [Instalar via Chocolatey: Git (git)] ****",
            'changed: [h] => {"changed": true, "stdout": "tool_jah_instalado", "stdout_lines": ["tool_jah_instalado"]}',
            "TASK [Validação final - softwares instalados (caminhos completos, sem PATH)] ****",
            'changed: [h] => {"changed": true, "stdout_lines": ["[Git] encontrado em C:\\\\Git\\\\git.exe"]}',
        ]
        tools = [_tool("git", "Git", package_name="git")]
        outcomes = parse_tool_outcomes(stdout, tools)
        assert outcomes[0].status == "already_installed"

    def test_falha_generica_sem_marcador_ainda_e_reportada_como_falha(self) -> None:
        stdout = [
            "TASK [Instalar via Chocolatey: Foo (foo)] ****",
            'changed: [h] => {"changed": true, "stdout": "algo deu errado", "stdout_lines": ["algo deu errado"]}',
            "TASK [Validação final - softwares instalados (caminhos completos, sem PATH)] ****",
            'changed: [h] => {"changed": true, "stdout_lines": ["[Foo] NAO ENCONTRADO"]}',
        ]
        tools = [_tool("foo", "Foo", package_name="foo")]
        outcomes = parse_tool_outcomes(stdout, tools)
        assert outcomes[0].status == "failed"
        assert outcomes[0].message

    def test_sincronizacao_nao_chegou_na_validacao_fica_unknown_nao_failed(self) -> None:
        # Sem a task de validação (ex: conexão caiu no meio), não podemos
        # afirmar que falhou — isso seria um falso negativo.
        stdout = [
            "TASK [Instalar via Chocolatey: Foo (foo)] ****",
            'changed: [h] => {"changed": true, "stdout": "instalando...", "stdout_lines": ["instalando..."]}',
        ]
        tools = [_tool("foo", "Foo", package_name="foo")]
        outcomes = parse_tool_outcomes(stdout, tools)
        assert outcomes[0].status == "unknown"

    def test_stdout_vazio_nao_quebra(self) -> None:
        outcomes = parse_tool_outcomes([], [_tool("x", "X", package_name="x")])
        assert outcomes[0].status == "unknown"

    def test_lista_de_ferramentas_vazia(self) -> None:
        assert parse_tool_outcomes(["qualquer coisa"], []) == []
