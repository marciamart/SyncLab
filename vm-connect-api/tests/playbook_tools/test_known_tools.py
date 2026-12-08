from __future__ import annotations

import pytest

from app.playbook_tools.known_tools import (
    KnownToolEntry,
    InstallMethod,
    _KNOWN_TOOLS,
    _score_candidate,
    try_resolve_known_tool,
)


class TestNormalizeAndScoring:
    def test_score_candidate_exato_bate(self) -> None:
        entry = next(e for e in _KNOWN_TOOLS if e.slug == "python311")
        score = _score_candidate(entry, "Python 3.11", [])
        assert score >= 80

    def test_score_candidate_display_name(self) -> None:
        entry = next(e for e in _KNOWN_TOOLS if e.slug == "git")
        # display_name = "Git for Windows"
        score = _score_candidate(entry, "Git for Windows", [])
        assert score >= 80
        score_short = _score_candidate(entry, "Git", [])
        assert score_short >= 80

    def test_score_desconhecido_baixo(self) -> None:
        entry = next(e for e in _KNOWN_TOOLS if e.slug == "vscode")
        score = _score_candidate(entry, "Blender 3D Animation", [])
        assert score < 50


class TestTryResolveKnownTool:
    def test_resolve_python_311_exato(self) -> None:
        result = try_resolve_known_tool("Python 3.11")
        assert result is not None
        assert result.install_method == InstallMethod.EXE
        assert result.binary_path is not None
        assert "python.exe" in result.binary_path
        assert result.download_url is not None
        assert "python.org" in result.download_url
        assert result.version is not None

    def test_resolve_git_variacoes(self) -> None:
        for raw in ["Git", "git for windows", "  Git-For-Windows  ", "git.exe"]:
            result = try_resolve_known_tool(raw)
            assert result is not None, f"deveria ter batido com Git: '{raw}'"
            assert result.install_method == InstallMethod.EXE

    def test_resolve_node_js(self) -> None:
        result = try_resolve_known_tool("Node.js 22")
        assert result is not None
        assert result.install_method == InstallMethod.MSI
        assert result.binary_path is not None
        assert "node.exe" in result.binary_path

    def test_resolve_7zip_via_hint(self) -> None:
        result = try_resolve_known_tool(
            "descompactador zip",
            user_hints=["7zip", "compactador"],
        )
        assert result is not None
        assert result.display_name and "7-Zip" in result.display_name

    def test_entrada_vazia_retorna_none(self) -> None:
        assert try_resolve_known_tool("") is None
        assert try_resolve_known_tool("    ") is None

    def test_ferramenta_desconhecida_retorna_none(self) -> None:
        # Entrada 100% artificial, não contém slug/display de NENHUMA das 33+ known tools.
        # (Antes usava "Blender..." que agora cai no slug blender via partial match.)
        result = try_resolve_known_tool("SuperFerramentaXYZ123 UFC Lab 2099 NaoExiste")
        assert result is None


class TestKnownToolsIntegrity:
    def test_todos_os_known_possuem_campos_obrigatorios(self) -> None:
        assert len(_KNOWN_TOOLS) >= 10, (
            f"Tabela known_tools está pequena? Encontradas {len(_KNOWN_TOOLS)} "
            "entradas. Deveria ter 12 (Git, Python, Node, VSCode, 7z, Java, etc)."
        )
        for entry in _KNOWN_TOOLS:
            assert isinstance(entry.slug, str) and len(entry.slug) > 0
            assert isinstance(entry.display_name, str)
            assert isinstance(entry.version, str)
            assert isinstance(entry.install_method, InstallMethod)
            # binary_path sempre obrigatório
            assert entry.binary_path, f"{entry.slug} não tem binary_path"
            if entry.install_method == InstallMethod.CHOCOLATEY:
                # para método choco, package_name é obrigatório (exceto o próprio Chocolatey)
                if entry.slug != "chocolatey":
                    assert entry.package_name, f"{entry.slug} (choco) não tem package_name"
            if entry.install_method in (InstallMethod.ZIP, InstallMethod.MSI, InstallMethod.EXE):
                assert entry.download_url, f"{entry.slug} ({entry.install_method.value}) não tem download_url"
                assert entry.install_path, f"{entry.slug} não tem install_path"
