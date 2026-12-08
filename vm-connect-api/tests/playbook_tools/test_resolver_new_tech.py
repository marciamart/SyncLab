"""Testes da correção do Mini Agent para TECNOLOGIAS NOVAS (fora do catálogo).

Cada teste aqui cobre uma das falhas reais encontradas na revisão de 2026-09-10:
busca que zerava com nome versionado, dependência do pacote `openai` que nunca
esteve no requirements, pacote errado vencendo a vaga, e validações HTTP que
reprovavam arquivos legítimos.
"""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from app.playbook_tools.resolver_agent import (
    CandidateStatus,
    ChocoPackageSearchHit,
    InstallMethod,
    RagContext,
    ToolCandidate,
    ToolResolverAgent,
    WebSearchHit,
    _block_mismatched_candidates,
    _candidates_from_llm_payload,
    _candidates_from_rag,
    _choco_shim_path,
    _content_length_from_headers,
    _filename_from_headers,
    _looks_related,
    _query_variants,
    _significant_tokens,
    _validate_headers_for_ext,
)


class TestQueryNormalization:
    """A busca falhava com 0 resultados sempre que o usuário digitava a versão."""

    def test_remove_versao_e_ruido(self) -> None:
        assert _significant_tokens("PostgreSQL 16") == ["postgresql"]
        assert _significant_tokens("Blender 4.2 windows x64") == ["blender"]
        assert _significant_tokens("Houdini FX 19.5") == ["houdini", "fx"]

    def test_variantes_da_mais_especifica_para_a_mais_generica(self) -> None:
        variants = _query_variants("postgresql 16")
        assert variants[0] == "postgresql 16"
        assert "postgresql" in variants

    def test_variantes_sem_duplicatas(self) -> None:
        variants = _query_variants("rust")
        assert len(variants) == len(set(v.lower() for v in variants))


class TestRelevanciaDoCandidato:
    """Não instalar o software ERRADO é mais importante que sempre instalar algo."""

    def test_pacote_com_nome_parecido_e_relacionado(self) -> None:
        assert _looks_related("kubernetes cli", "kubernetes-cli")
        assert _looks_related("vs code", "vscode")
        assert _looks_related("java 19", "javaruntime")

    def test_token_generico_nao_basta_para_relacionar(self) -> None:
        # 'cli' é genérico: sem esta regra, "kubernetes cli" aceitava qualquer
        # outro CLI do repositório (kyverno-cli, tanzu-cli, cilium-cli).
        assert not _looks_related("kubernetes cli", "kyverno-cli")
        assert not _looks_related("kubernetes cli", "tanzu-cli")

    def test_pacote_totalmente_diferente_nao_e_relacionado(self) -> None:
        assert not _looks_related("houdini fx", "quixelbridge")

    def test_display_name_do_llm_nao_mascara_o_pacote_errado(self) -> None:
        # O LLM rotulava o pacote 'quixelbridge' como "Houdini FX"; a relação
        # tem que ser medida pelo package_name, nunca pelo display_name.
        cands = _candidates_from_llm_payload(
            {
                "candidates": [
                    {
                        "install_method": "chocolatey",
                        "display_name": "Houdini FX",
                        "version": "19.5",
                        "package_name": "quixelbridge",
                        "binary_path": "C:\\x\\y.exe",
                    }
                ]
            },
            "houdini fx",
            source="llm_rag",
        )
        assert len(cands) == 1
        assert cands[0].unrelated_to_request is True

    def test_candidato_sem_relacao_e_bloqueado_antes_da_rede(self) -> None:
        cand = ToolCandidate(
            order=0,
            install_method=InstallMethod.CHOCOLATEY,
            display_name="Houdini FX",
            version="",
            package_name="quixelbridge",
            binary_path="C:\\x\\y.exe",
            unrelated_to_request=True,
        )
        rag = RagContext(
            choco_hits=[
                ChocoPackageSearchHit(
                    package_id="quixelbridge",
                    version="1.0",
                    title="Quixel Bridge",
                    summary="Também integra com Houdini",
                    matched_on="summary",  # match fraco
                )
            ]
        )
        _block_mismatched_candidates([cand], "houdini fx", rag)
        assert cand.blocked_reason is not None
        assert "quixelbridge" in cand.blocked_reason

    def test_nome_comercial_diferente_e_liberado_por_match_forte(self) -> None:
        # "java 19" → "openjdk19": nomes diferentes, mas a busca casou por
        # título, então NÃO pode ser bloqueado.
        cand = ToolCandidate(
            order=0,
            install_method=InstallMethod.CHOCOLATEY,
            display_name="OpenJDK 19",
            version="19",
            package_name="openjdk19",
            binary_path="C:\\x\\java.exe",
            unrelated_to_request=True,
        )
        rag = RagContext(
            choco_hits=[
                ChocoPackageSearchHit(
                    package_id="openjdk19",
                    version="19",
                    title="OpenJDK Java 19",
                    matched_on="title",
                )
            ]
        )
        _block_mismatched_candidates([cand], "java 19", rag)
        assert cand.blocked_reason is None


class TestCandidatosDeterministicosDoRag:
    """Rede de segurança: sem LLM o agente ainda tem que configurar a ferramenta."""

    def test_constroi_candidato_chocolatey_a_partir_da_busca(self) -> None:
        rag = RagContext(
            choco_hits=[
                ChocoPackageSearchHit(
                    package_id="neovim", version="0.10.0", title="Neovim", matched_on="id"
                )
            ]
        )
        cands = _candidates_from_rag("neovim", rag)
        assert len(cands) == 1
        assert cands[0].source == "choco_repo_scrape"
        assert cands[0].package_name == "neovim"
        assert cands[0].binary_path == _choco_shim_path("neovim")

    def test_match_fraco_nao_vira_candidato_automatico(self) -> None:
        rag = RagContext(
            choco_hits=[
                ChocoPackageSearchHit(
                    package_id="quixelbridge",
                    version="1.0",
                    title="Quixel Bridge",
                    summary="integra com Houdini",
                    matched_on="summary",
                )
            ]
        )
        assert _candidates_from_rag("houdini fx", rag) == []

    def test_url_de_download_direto_vira_candidato(self) -> None:
        rag = RagContext(
            web_hits=[
                WebSearchHit(
                    url="https://github.com/neovim/neovim/releases/download/v0.10.0/nvim-win64.msi",
                    title="neovim/neovim v0.10.0",
                )
            ]
        )
        cands = _candidates_from_rag("neovim", rag)
        assert len(cands) == 1
        assert cands[0].install_method == InstallMethod.MSI
        assert cands[0].install_path  # nunca None: exigido pelo schema
        assert cands[0].binary_path

    def test_pagina_html_nao_vira_candidato_de_download(self) -> None:
        rag = RagContext(web_hits=[WebSearchHit(url="https://neovim.io/download/")])
        assert _candidates_from_rag("neovim", rag) == []


class TestNormalizacaoDeCandidatosDoLLM:
    """O LLM esquece campos o tempo todo; deduzir é melhor que descartar."""

    def test_binary_path_ausente_e_deduzido_pelo_shim(self) -> None:
        cands = _candidates_from_llm_payload(
            {
                "candidates": [
                    {
                        "install_method": "chocolatey",
                        "display_name": "Rust",
                        "version": "1.80",
                        "package_name": "rust",
                    }
                ]
            },
            "rust",
            source="llm_rag",
        )
        assert len(cands) == 1, "candidato descartado por falta de binary_path"
        assert cands[0].binary_path == _choco_shim_path("rust")
        assert cands[0].binary_path_is_guess is True

    def test_install_path_ausente_e_deduzido(self) -> None:
        cands = _candidates_from_llm_payload(
            {
                "candidates": [
                    {
                        "install_method": "msi",
                        "display_name": "Neovim",
                        "version": "0.10.0",
                        "download_url": "https://example.org/nvim-win64.msi",
                    }
                ]
            },
            "neovim",
            source="llm_rag",
        )
        assert len(cands) == 1
        assert cands[0].install_path
        assert cands[0].binary_path

    def test_metodo_e_corrigido_pela_extensao_do_url(self) -> None:
        cands = _candidates_from_llm_payload(
            {
                "candidates": [
                    {
                        "install_method": "exe",  # errado: o URL é .msi
                        "display_name": "Neovim",
                        "version": "0.10.0",
                        "download_url": "https://example.org/nvim-win64.msi",
                        "install_path": "C:\\Neovim",
                        "binary_path": "C:\\Neovim\\nvim.exe",
                    }
                ]
            },
            "neovim",
            source="llm_rag",
        )
        assert cands[0].install_method == InstallMethod.MSI


class TestSandboxHttp:
    """Validações que reprovavam arquivos legítimos."""

    def test_content_range_206_da_o_tamanho_real(self) -> None:
        # Com Range de 8KB o Content-Length vale 8193; o total só existe em
        # Content-Range. Sem isso o fallback GET-Range reprovava tudo.
        headers = {"content-length": "8193", "content-range": "bytes 0-8192/374221136"}
        assert _content_length_from_headers(206, headers) == 374221136

    def test_get_range_de_arquivo_valido_passa(self) -> None:
        ok, size, reason = _validate_headers_for_ext(
            "https://x.y/setup.exe",
            InstallMethod.EXE,
            206,
            {"content-length": "8193", "content-range": "bytes 0-8192/374221136"},
        )
        assert ok is True, reason
        assert size == 374221136

    def test_content_disposition_define_a_extensao(self) -> None:
        # VS Code e afins redirecionam para um URL sem extensão e informam o
        # nome do arquivo apenas no header.
        headers = {
            "content-disposition": 'attachment; filename="VSCodeSetup-x64-1.95.1.exe"',
            "content-length": "90000000",
        }
        assert _filename_from_headers("https://cdn.x/dbazure/download/stable/abc", headers).endswith(".exe")
        ok, _size, reason = _validate_headers_for_ext(
            "https://cdn.x/dbazure/download/stable/abc", InstallMethod.EXE, 200, headers
        )
        assert ok is True, reason

    def test_content_type_binario_sem_extensao_passa(self) -> None:
        ok, _size, reason = _validate_headers_for_ext(
            "https://cdn.x/download/latest",
            InstallMethod.EXE,
            200,
            {"content-type": "application/x-msdownload", "content-length": "12721664"},
        )
        assert ok is True, reason

    def test_pagina_html_e_reprovada(self) -> None:
        ok, _size, reason = _validate_headers_for_ext(
            "https://www.python.org/downloads/",
            InstallMethod.EXE,
            200,
            {"content-type": "text/html; charset=utf-8"},
        )
        assert ok is False
        assert "página" in (reason or "")

    def test_arquivo_pequeno_demais_e_reprovado(self) -> None:
        ok, _size, reason = _validate_headers_for_ext(
            "https://x.y/setup.exe", InstallMethod.EXE, 200, {"content-length": "512"}
        )
        assert ok is False
        assert "pequeno" in (reason or "")


class TestPrioridadeComFalhaDeRede:
    """Um timeout no candidato certo não pode entregar a vaga ao candidato errado."""

    def test_candidato_transitorio_e_reavaliado_antes_de_aceitar_o_seguinte(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import app.playbook_tools.resolver_agent as mod

        certo = ToolCandidate(
            order=0,
            install_method=InstallMethod.CHOCOLATEY,
            display_name="Kubernetes CLI",
            version="",
            package_name="kubernetes-cli",
            binary_path="C:\\x\\k.exe",
        )
        errado = ToolCandidate(
            order=1,
            install_method=InstallMethod.CHOCOLATEY,
            display_name="Kyverno CLI",
            version="",
            package_name="kyverno-cli",
            binary_path="C:\\x\\ky.exe",
        )
        chamadas: dict[str, int] = {"kubernetes-cli": 0}

        def fake_sandbox(cand: ToolCandidate) -> None:
            if cand.package_name == "kubernetes-cli":
                chamadas["kubernetes-cli"] += 1
                if chamadas["kubernetes-cli"] == 1:
                    # 1ª tentativa: timeout de rede
                    cand.status = CandidateStatus.FAILED
                    cand.failure_reason = "timeout"
                    cand.transient_failure = True
                else:
                    cand.status = CandidateStatus.PASSED
                return
            cand.status = CandidateStatus.PASSED

        monkeypatch.setattr(mod, "_run_sandbox_for_candidate", fake_sandbox)
        winner, idx, _tries = ToolResolverAgent._run_sandbox_round([certo, errado])

        assert winner is certo, "o candidato errado ganhou por causa de um timeout"
        assert idx == 0


class TestLLMSemSDK:
    """O pacote `openai` nunca esteve no requirements.txt: o agente tem que
    funcionar só com httpx (dependência real do projeto)."""

    def test_chamada_via_httpx_quando_sdk_ausente(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import app.playbook_tools.resolver_agent as mod

        monkeypatch.setenv("OPENAI_API_KEY", "sk-test-123")
        monkeypatch.delenv("OPEN_ROUTER_API_KEY", raising=False)

        fake_response = MagicMock()
        fake_response.status_code = 200
        fake_response.json.return_value = {
            "choices": [
                {
                    "message": {
                        "content": (
                            '{"candidates": [{"install_method": "chocolatey", '
                            '"display_name": "Neovim", "version": "0.10.0", '
                            '"package_name": "neovim", '
                            '"binary_path": "C:\\\\tools\\\\nvim.exe"}]}'
                        )
                    }
                }
            ]
        }
        fake_client = MagicMock()
        fake_client.__enter__.return_value.post.return_value = fake_response
        fake_client.__exit__.return_value = False
        monkeypatch.setattr(mod.httpx, "Client", lambda *a, **kw: fake_client)

        cands, raw, err = mod._try_llm_generate_candidates("neovim", [], rag=RagContext())

        assert err is None, err
        assert raw
        assert cands and cands[0].package_name == "neovim"

    def test_chave_com_aspas_do_env_file_e_limpa(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # docker-compose env_file pode entregar o valor com as aspas do .env,
        # o que gerava 401 silencioso no header Authorization.
        import app.playbook_tools.resolver_agent as mod

        monkeypatch.setenv("OPENAI_API_KEY", '"sk-proj-abc"')
        assert mod._clean_env("OPENAI_API_KEY") == "sk-proj-abc"

    def test_sem_chave_nenhum_provedor_configurado(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import app.playbook_tools.resolver_agent as mod

        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        monkeypatch.delenv("OPEN_ROUTER_API_KEY", raising=False)
        assert mod._any_llm_configured() is False
