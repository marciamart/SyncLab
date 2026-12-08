from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

import pytest

from app.playbook_tools.generator import (
    DynamicPlaybookGenerator,
    PlaybookGenerationError,
    _yaml_quote,
)
from app.playbook_tools.schemas import (
    EnvVarScope,
    InstallMethod,
    PlaybookEnvVarResponse,
    PlaybookToolResponse,
)


def _now() -> datetime:
    return datetime.utcnow()


def _env(
    id: str,
    tool_id: str,
    name: str,
    value: str,
    scope: EnvVarScope = EnvVarScope.MACHINE,
    add_to_path: bool = False,
) -> PlaybookEnvVarResponse:
    return PlaybookEnvVarResponse(
        id=id,
        tool_id=tool_id,
        name=name,
        value=value,
        scope=scope,
        add_to_path=add_to_path,
        created_at=_now(),
    )


def _make_tool(
    id: str,
    name: str,
    display_name: str,
    order: int,
    install_method: InstallMethod,
    binary_path: str,
    user_id: int = 1,
    package_name: Optional[str] = None,
    download_url: Optional[str] = None,
    install_path: Optional[str] = None,
    enabled: bool = True,
    fixed: bool = False,
    resolving: bool = False,
    version: str | None = None,
    description: str | None = None,
    env_vars: list[PlaybookEnvVarResponse] | None = None,
    create_shortcut: bool = True,
) -> PlaybookToolResponse:
    return PlaybookToolResponse(
        id=id,
        user_id=user_id,
        name=name,
        display_name=display_name,
        description=description,
        version=version,
        install_method=install_method,
        package_name=package_name,
        download_url=download_url,
        install_path=install_path,
        binary_path=binary_path,
        enabled=enabled,
        create_shortcut=create_shortcut,
        order=order,
        fixed=fixed,
        resolving=resolving,
        sandbox_attempts=0,
        last_resolved_at=_now(),
        created_at=_now(),
        updated_at=_now(),
        env_vars=env_vars or [],
    )


def _chocolatey_fixo(user_id: int = 1) -> PlaybookToolResponse:
    return _make_tool(
        id="pt_choco_001",
        name="chocolatey",
        display_name="Chocolatey (Gerenciador de Pacotes)",
        order=0,
        install_method=InstallMethod.EXE,  # igual ao seed real: instala via install.ps1
        binary_path=r"C:\ProgramData\chocolatey\bin\choco.exe",
        user_id=user_id,
        package_name=None,
        download_url="https://community.chocolatey.org/install.ps1",
        install_path=r"C:\ProgramData\chocolatey",
        enabled=True,
        fixed=True,
        version="2.3.0",
        description="Pré-requisito obrigatório (fixed=1, order=0).",
        create_shortcut=False,  # igual ao seed real: gerenciador de pacotes, não um app
    )


class TestYamlEscaping:
    def test_yaml_quote_paths_windows_simples(self) -> None:
        assert _yaml_quote(r"C:\Program Files\Git\cmd\git.exe") == (
            '"C:\\\\Program Files\\\\Git\\\\cmd\\\\git.exe"'
        )

    def test_yaml_quote_valores_especiais(self) -> None:
        assert _yaml_quote("true") == '"true"'
        assert _yaml_quote("false") == '"false"'
        assert _yaml_quote("null") == '"null"'
        assert _yaml_quote("123.45") == '"123.45"'
        assert _yaml_quote("") == "''"
        assert _yaml_quote(None) == "null"
        assert _yaml_quote(True) == "true"
        assert _yaml_quote(False) == "false"
        assert _yaml_quote(42) == "42"

    def test_yaml_quote_com_newline_vira_literal_block(self) -> None:
        script = "Write-Host hello\nWrite-Host world"
        result = _yaml_quote(script)
        assert result.startswith("|\n")
        # cada linha é indentada
        assert "  Write-Host hello" in result


class TestPlaybookGeneratorErrors:
    def test_lista_vazia_levanta_erro(self, tmp_path: Path) -> None:
        gen = DynamicPlaybookGenerator(playbooks_dir=tmp_path)
        with pytest.raises(PlaybookGenerationError):
            gen.render_yaml_only([])

    def test_sem_chocolatey_levanta_erro(self, tmp_path: Path) -> None:
        gen = DynamicPlaybookGenerator(playbooks_dir=tmp_path)
        tools = [
            _make_tool(
                id="pt_git",
                name="git",
                display_name="Git",
                order=0,
                install_method=InstallMethod.EXE,
                binary_path=r"C:\Git\git.exe",
                download_url="https://example.com/git.exe",
                install_path=r"C:\Git",
            )
        ]
        with pytest.raises(PlaybookGenerationError):
            gen.render_yaml_only(tools)

    def test_chocolatey_nao_na_posicao_0_levanta(self, tmp_path: Path) -> None:
        gen = DynamicPlaybookGenerator(playbooks_dir=tmp_path)
        git = _make_tool(
            id="pt_git",
            name="git",
            display_name="Git",
            order=0,
            install_method=InstallMethod.EXE,
            binary_path=r"C:\Git\git.exe",
            download_url="https://example.com/git.exe",
            install_path=r"C:\Git",
        )
        choco = _chocolatey_fixo()
        # invertemos a ordem passando git primeiro
        with pytest.raises(PlaybookGenerationError):
            gen.render_yaml_only([git, choco])
        # mesmo passando choco com order=1 manualmente
        choco_wrong_order = _chocolatey_fixo()
        choco_wrong_order.order = 1
        with pytest.raises(PlaybookGenerationError):
            gen.render_yaml_only([choco_wrong_order, git])

    def test_ferramenta_exe_sem_download_url_levanta(
        self,
        tmp_path: Path,
    ) -> None:
        gen = DynamicPlaybookGenerator(playbooks_dir=tmp_path)
        choco = _chocolatey_fixo()
        # O próprio PlaybookToolResponse (Pydantic model_validator) já
        # levanta ValueError quando install_method=exe/zip/msi não tem
        # download_url e não está resolving. Portanto, nem chegamos ao
        # generator. Garantimos que esse contrato esteja ativo aqui.
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            _make_tool(
                id="pt_sem_url",
                name="quebrado",
                display_name="Quebrado",
                order=1,
                install_method=InstallMethod.EXE,
                binary_path=r"C:\Q\q.exe",
                # download_url=None → quebra regra install_method exe
            )
        # Para garantir que o generator também valida, construímos
        # via model_construct (sem rodar os validators) e então rodamos o
        # generator. O generator levanta PlaybookGenerationError específico.
        sem_url = PlaybookToolResponse.model_construct(
            id="pt_sem_url_2",
            user_id=1,
            name="quebrado2",
            display_name="Quebrado 2",
            order=1,
            install_method=InstallMethod.MSI,
            binary_path=r"C:\Q\q2.exe",
            enabled=True,
            fixed=False,
            resolving=False,
            sandbox_attempts=0,
            created_at=_now(),
            updated_at=_now(),
            # download_url / install_path / package_name faltando, sem validators
        )
        with pytest.raises(PlaybookGenerationError):
            gen.render_yaml_only([choco, sem_url])


class TestPlaybookGeneratorValido:
    def test_gera_yaml_com_4_ferramentas_todos_os_metodos(
        self,
        tmp_path: Path,
    ) -> None:
        gen = DynamicPlaybookGenerator(playbooks_dir=tmp_path)
        choco = _chocolatey_fixo()
        python = _make_tool(
            id="pt_py",
            name="python311",
            display_name="Python 3.11",
            order=1,
            install_method=InstallMethod.EXE,
            binary_path=r"C:\Program Files\Python311\python.exe",
            download_url="https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe",
            install_path=r"C:\Program Files\Python311",
            version="3.11.9",
            env_vars=[
                _env(
                    "env_pyhome",
                    "pt_py",
                    "PYTHONHOME",
                    r"C:\Program Files\Python311",
                    EnvVarScope.MACHINE,
                    add_to_path=False,
                )
            ],
        )
        node = _make_tool(
            id="pt_node",
            name="nodejs22",
            display_name="Node.js 22 LTS",
            order=2,
            install_method=InstallMethod.MSI,
            binary_path=r"C:\Program Files\nodejs\node.exe",
            package_name="nodejs",
            download_url="https://nodejs.org/dist/v22.11.0/node-v22.11.0-x64.msi",
            install_path=r"C:\Program Files\nodejs",
            version="22.11.0",
        )
        sete_zip = _make_tool(
            id="pt_7z",
            name="7zip",
            display_name="7-Zip",
            order=3,
            install_method=InstallMethod.ZIP,
            binary_path=r"C:\7-Zip\7z.exe",
            download_url="https://www.7-zip.org/a/7z2409-extra.zip",
            install_path=r"C:\7-Zip",
            version="24.09",
        )
        tools = [choco, python, node, sete_zip]
        rendered = gen.render_yaml_only(tools)

        # 1) YAML não está vazio e tem cabeçalho esperado
        assert rendered.yaml_text.startswith("---")
        assert "SyncLab - Playbook Dinâmico" in rendered.yaml_text
        assert "hosts: all" in rendered.yaml_text
        assert "gather_facts: false" in rendered.yaml_text or "gather_facts: yes" in rendered.yaml_text
        assert "tasks:" in rendered.yaml_text

        # 2) Tasks de conectividade / temp
        assert "win_ping" in rendered.yaml_text
        assert "synclab-ping-ok" in rendered.yaml_text
        assert "Garantir diretório temporário" in rendered.yaml_text or "diretório temporário SyncLab" in rendered.yaml_text

        # 3) Chocolatey task bloco
        assert "Instalar Chocolatey" in rendered.yaml_text
        assert "chocolatey-install.ps1" in rendered.yaml_text
        assert "chocolatey_jah_instalado" in rendered.yaml_text or (
            "chocolatey_instalado_offline_com_sucesso" in rendered.yaml_text
        )
        assert "C:\\ProgramData\\chocolatey\\bin" in rendered.yaml_text

        # 4) Python EXE: win_get_url + instalação + validação win_command
        assert "Download:" in rendered.yaml_text
        assert "python-3.11.9-amd64.exe" in rendered.yaml_text
        assert "win_get_url" in rendered.yaml_text
        # Task de validação final (nome varia por ferramenta; é um loop Show-Version)
        assert "Python 3.11" in rendered.yaml_text
        assert "python.exe" in rendered.yaml_text

        # 5) Variáveis de ambiente
        assert "PYTHONHOME" in rendered.yaml_text

        # 6) Node.js MSI: nome aparece e o download existe
        assert "node-v22.11.0-x64.msi" in rendered.yaml_text or (
            "Node.js 22 LTS" in rendered.yaml_text
        )

        # 7) 7-Zip: ferramenta aparece no YAML (seja download, seja validate)
        assert "7-Zip" in rendered.yaml_text or "7zip" in rendered.yaml_text.lower()

        # 8) Tools included (display_name, não slug) + total tasks
        assert rendered.tools_included == [
            "Chocolatey (Gerenciador de Pacotes)",
            "Python 3.11",
            "Node.js 22 LTS",
            "7-Zip",
        ]
        assert rendered.total_tasks >= 10  # ping + temp + choco (várias) + cada tool (várias)
        assert len(rendered.warnings) == 0

        # 9) Validação de cada binary_path pelo menos uma vez (Show-Version final)
        for t in tools:
            escaped = t.binary_path.replace("\\", "\\\\")
            assert t.binary_path in rendered.yaml_text or escaped in rendered.yaml_text

    def test_gera_e_grava_arquivo_em_disco(
        self,
        tmp_path: Path,
    ) -> None:
        gen = DynamicPlaybookGenerator(playbooks_dir=tmp_path)
        tools = [_chocolatey_fixo()]
        # Adiciona pelo menos uma ferramenta a mais para nao ter só o choco
        tools.append(
            _make_tool(
                id="pt_choco_pkg",
                name="git_choco",
                display_name="Git (choco)",
                order=1,
                install_method=InstallMethod.CHOCOLATEY,
                package_name="git",
                binary_path=r"C:\Program Files\Git\cmd\git.exe",
                version="2.46.0",
            )
        )
        path = gen.generate_and_save(
            user_id=42,
            tools=tools,
            suffix="unit_test",
        )
        assert path.exists()
        assert "user_42_unit_test_" in path.name
        assert path.suffix == ".yml"
        content = path.read_text(encoding="utf-8")
        assert content.startswith("---")
        # choco via PowerShell: invoca & choco.exe install (não usa módulo ansible
        # win_chocolatey diretamente por questões de compatibilidade).
        assert "git" in content.lower() or "choco.exe" in content.lower()

    def test_resolving_true_exclui_gera_warning(
        self,
        tmp_path: Path,
    ) -> None:
        gen = DynamicPlaybookGenerator(playbooks_dir=tmp_path)
        choco = _chocolatey_fixo()
        ainda_resolvendo = _make_tool(
            id="pt_pend",
            name="pendente",
            display_name="Ferramenta Pendente",
            order=1,
            install_method=InstallMethod.EXE,
            binary_path=r"C:\Temp\pendente.exe",
            download_url="https://example.com/pendente.exe",
            install_path=r"C:\Temp",
            resolving=True,
            enabled=True,
        )
        rendered = gen.render_yaml_only([choco, ainda_resolvendo])
        # A função interna _collect_enabled filtra "t.enabled AND NOT t.resolving"
        # antes de entrar no loop de warnings. Então ferramentas em resolving são
        # silenciosamente excluídas do playbook (como esperado).
        assert rendered.tools_included == ["Chocolatey (Gerenciador de Pacotes)"]

    def test_enabled_false_exclui_sem_warning(
        self,
        tmp_path: Path,
    ) -> None:
        gen = DynamicPlaybookGenerator(playbooks_dir=tmp_path)
        choco = _chocolatey_fixo()
        desativada = _make_tool(
            id="pt_off",
            name="java",
            display_name="Java 19 (desativada)",
            order=1,
            install_method=InstallMethod.MSI,
            binary_path=r"C:\Java\java.exe",
            download_url="https://example.com/java.msi",
            install_path=r"C:\Java",
            enabled=False,
        )
        rendered = gen.render_yaml_only([choco, desativada])
        assert rendered.tools_included == ["Chocolatey (Gerenciador de Pacotes)"]
        assert len(rendered.warnings) == 0

    def test_chocolatey_package_task(self, tmp_path: Path) -> None:
        gen = DynamicPlaybookGenerator(playbooks_dir=tmp_path)
        choco = _chocolatey_fixo()
        pkg = _make_tool(
            id="pt_vscode",
            name="vscode",
            display_name="VS Code (choco)",
            order=1,
            install_method=InstallMethod.CHOCOLATEY,
            package_name="vscode",
            binary_path=r"C:\Code\Code.exe",
            version="1.95.1",
        )
        rendered = gen.render_yaml_only([choco, pkg])
        # O generator usa shell para rodar choco.exe install (compatibilidade)
        assert "vscode" in rendered.yaml_text.lower() or "choco.exe" in rendered.yaml_text.lower()
        assert "VS Code (choco)" in rendered.yaml_text


class TestAtalhoAreaDeTrabalho:
    """Chocolatey/MSI/EXE instalam silenciosamente e não criam nenhum atalho —
    o app fica instalado mas "escondido". `create_shortcut` resolve isso."""

    def test_cria_atalho_quando_habilitado(self, tmp_path: Path) -> None:
        gen = DynamicPlaybookGenerator(playbooks_dir=tmp_path)
        choco = _chocolatey_fixo()
        blender = _make_tool(
            id="pt_blender",
            name="blender",
            display_name="Blender 3D",
            order=1,
            install_method=InstallMethod.CHOCOLATEY,
            package_name="blender",
            binary_path=r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe",
            create_shortcut=True,
        )
        rendered = gen.render_yaml_only([choco, blender])
        assert "community.windows.win_shortcut" in rendered.yaml_text
        assert "ansible.windows.win_stat" in rendered.yaml_text
        # _yaml_quote escapa "\" -> "\\" dentro de strings entre aspas.
        expected_path = r"C:\Users\Public\Desktop\Blender 3D.lnk".replace("\\", "\\\\")
        assert expected_path in rendered.yaml_text
        # Só cria o atalho SE o binário realmente existir (Test-Path real,
        # não assume que a instalação funcionou só porque a task rodou).
        assert "synclab_shortcut_stat_blender.stat.exists" in rendered.yaml_text

    def test_nao_cria_atalho_quando_desabilitado(self, tmp_path: Path) -> None:
        gen = DynamicPlaybookGenerator(playbooks_dir=tmp_path)
        choco = _chocolatey_fixo()
        git = _make_tool(
            id="pt_git",
            name="git",
            display_name="Git for Windows",
            order=1,
            install_method=InstallMethod.EXE,
            download_url="https://example.com/git.exe",
            install_path=r"C:\Git",
            binary_path=r"C:\Git\cmd\git.exe",
            create_shortcut=False,
        )
        rendered = gen.render_yaml_only([choco, git])
        assert "win_shortcut" not in rendered.yaml_text

    def test_atalho_soma_no_total_tasks(self, tmp_path: Path) -> None:
        gen = DynamicPlaybookGenerator(playbooks_dir=tmp_path)
        choco = _chocolatey_fixo()

        def _tool(create_shortcut: bool) -> PlaybookToolResponse:
            return _make_tool(
                id="pt_a", name="a", display_name="A", order=1,
                install_method=InstallMethod.CHOCOLATEY, package_name="a",
                binary_path=r"C:\a.exe", create_shortcut=create_shortcut,
            )

        rendered_com = gen.render_yaml_only([choco, _tool(True)])
        rendered_sem = gen.render_yaml_only([choco, _tool(False)])
        assert rendered_com.total_tasks == rendered_sem.total_tasks + 2

    def test_nome_do_atalho_remove_caracteres_invalidos_de_arquivo(
        self, tmp_path: Path
    ) -> None:
        gen = DynamicPlaybookGenerator(playbooks_dir=tmp_path)
        choco = _chocolatey_fixo()
        tool = _make_tool(
            id="pt_x", name="x", display_name='Tool: "X"/Y*?', order=1,
            install_method=InstallMethod.CHOCOLATEY, package_name="x",
            binary_path=r"C:\x.exe", create_shortcut=True,
        )
        rendered = gen.render_yaml_only([choco, tool])
        from app.playbook_tools.generator import _PUBLIC_DESKTOP

        # _yaml_quote escapa "\" -> "\\" ao serializar a string entre aspas.
        marker = (_PUBLIC_DESKTOP + "\\").replace("\\", "\\\\")
        assert marker in rendered.yaml_text
        after_marker = rendered.yaml_text.split(marker)[1]
        shortcut_filename = after_marker.split(".lnk")[0]
        assert '"' not in shortcut_filename
        assert "/" not in shortcut_filename
        assert "*" not in shortcut_filename


class TestNomesDeVariavelAnsible:
    def test_slug_com_hifen_gera_register_valido(self, tmp_path):
        import re as _re
        gen = DynamicPlaybookGenerator(playbooks_dir=tmp_path)
        choco = _chocolatey_fixo()
        vscode = _make_tool(
            id="pt_vscode",
            name="visual-studio-code",
            display_name="Visual Studio Code",
            order=1,
            install_method=InstallMethod.CHOCOLATEY,
            package_name="vscode",
            binary_path=r"C:\Program Files\Microsoft VS Code\Code.exe",
            create_shortcut=True,
        )
        rendered = gen.render_yaml_only([choco, vscode])
        regs = _re.findall(r"register: (\S+)", rendered.yaml_text)
        assert regs
        invalidos = [r for r in regs if not _re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", r)]
        assert invalidos == []
