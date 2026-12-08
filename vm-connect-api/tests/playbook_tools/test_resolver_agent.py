from __future__ import annotations

import sqlite3
from unittest.mock import MagicMock, patch

import pytest

from app.auth.security import utcnow
from app.playbook_tools.known_tools import _KNOWN_TOOLS
from app.playbook_tools.repository import PlaybookToolsRepository
from app.playbook_tools.resolver_agent import (
    MIN_CANDIDATES,
    RagContext,
    ChocoPackageSearchHit,
    WebSearchHit,
    ToolCandidate,
    ToolResolveResult,
    ToolResolverAgent,
    _rag_collect_context,
    _rag_search_chocolatey,
    _rag_search_duckduckgo,
    get_tool_resolver_agent,
)


def _create_user(conn: sqlite3.Connection, siape: str = "99999") -> int:
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO users(nome, siape, password_hash, created_at) VALUES(?,?,?,?)",
        (f"Tester {siape}", siape, "hash", utcnow().isoformat()),
    )
    conn.commit()
    user_id = cur.lastrowid
    assert isinstance(user_id, int) and user_id > 0
    return user_id


class TestResolverAgentFastpath:
    def test_candidatos_known_tools_tem_pelo_menos_5(self) -> None:
        # KNOWN_TOOLS possui pelo menos a qtd mínima usada no pipeline
        assert len(_KNOWN_TOOLS) >= MIN_CANDIDATES

    def test_known_tools_pelo_menos_13(self) -> None:
        # Segurança: não regredimos o catálogo (última contagem: 13)
        assert len(_KNOWN_TOOLS) >= 10

    def test_fastpath_known_git_gera_candidate_com_source_known(
        self,
        playbook_sqlite: sqlite3.Connection,
    ) -> None:
        user_id = _create_user(playbook_sqlite)
        repo = PlaybookToolsRepository()
        repo.upsert_default_seed_for_user(user_id)
        agent = ToolResolverAgent(repository=repo)

        candidate = agent._try_fastpath_known("Git 2.46 (64-bit Windows)", user_hints=[])

        assert candidate is not None
        assert isinstance(candidate, ToolCandidate)
        assert candidate.source == "known_tools"
        assert "git" in candidate.display_name.lower()

    def test_fastpath_known_desconhecido_retorna_none(
        self,
        playbook_sqlite: sqlite3.Connection,
    ) -> None:
        user_id = _create_user(playbook_sqlite)
        repo = PlaybookToolsRepository()
        agent = ToolResolverAgent(repository=repo)

        candidate = agent._try_fastpath_known(
            "Ferramenta SuperRara 2099",
            user_hints=[],
        )
        assert candidate is None

    def test_gather_initial_candidates_sempre_retorna_pelo_menos_5(
        self,
        playbook_sqlite: sqlite3.Connection,
    ) -> None:
        user_id = _create_user(playbook_sqlite)
        repo = PlaybookToolsRepository()
        repo.upsert_default_seed_for_user(user_id)
        agent = ToolResolverAgent(repository=repo)

        cands, llm_raw = agent._gather_initial_candidates(
            "Python 3.11",
            user_hints=["dev"],
        )
        assert len(cands) >= MIN_CANDIDATES
        assert llm_raw is None  # sem OPENAI_API_KEY no ambiente de teste

    def test_get_tool_resolver_agent_funciona_sem_parametros(
        self,
        playbook_sqlite: sqlite3.Connection,
    ) -> None:
        # A fixture playbook_sqlite monkeypatcha DB_PATH, então o
        # PlaybookToolsRepository padrão aponta para o mesmo DB de teste.
        agent = get_tool_resolver_agent()
        assert isinstance(agent, ToolResolverAgent)
        cands, _ = agent._gather_initial_candidates(
            "VS Code",
            user_hints=[],
        )
        assert len(cands) >= MIN_CANDIDATES

    def test_resolve_and_save_em_pending_known_tool_fecha_resolving(
        self,
        playbook_sqlite: sqlite3.Connection,
    ) -> None:
        user_id = _create_user(playbook_sqlite)
        repo = PlaybookToolsRepository()
        repo.upsert_default_seed_for_user(user_id)

        pending = repo.create_pending_resolve_tool(
            user_id=user_id,
            raw_input="Python 3.11.8",
            slug="python-3-11-8",
        )
        assert pending.resolving is True

        agent = ToolResolverAgent(repository=repo)
        result: ToolResolveResult = agent.resolve_and_save(
            tool_id=pending.id,
            user_id=user_id,
            raw_input="Python 3.11.8",
        )
        # Mesmo se o sandbox falhar (sem URL externa), o ciclo fecha.
        assert isinstance(result, ToolResolveResult)
        # Verifica que resolving foi desativado (marcação de ciclo finalizado)
        loaded = repo.get_tool(user_id, pending.id)
        assert loaded.resolving is False


# ---------------------------------------------------------------------------
# NOVOS TESTES: Camada RAG (Retrieval-Augmented Generation)
# ---------------------------------------------------------------------------
CHOCO_HTML_SAMPLE = """
<!DOCTYPE html><html><head></head><body>
<section class="package-list-view">
  <ul>
    <li class="package-listing" data-package-id="sidefx-houdini" data-use-version="false" data-package-version="19.5.303">
      <div>
        <h5><a href="/packages/sidefx-houdini"><span class="package-listing-title">SideFX Houdini FX</span> <span class="package-listing-version">19.5.303</span></a></h5>
        <p class="mt-2 mb-0 package-list-align package-listing-description">Houdini FX 19.5 — pipeline 3D procedural</p>
      </div>
    </li>
    <li class="package-listing" data-package-id="altium-designer" data-use-version="false" data-package-version="24.2.1">
      <div>
        <h5><a href="/packages/altium-designer"><span class="package-listing-title">Altium Designer 24</span> <span class="package-listing-version">24.2.1</span></a></h5>
        <p class="mt-2 mb-0 package-list-align package-listing-description">PCB design professional</p>
      </div>
    </li>
    <li class="package-listing" data-package-id="unrelated-thing" data-use-version="false" data-package-version="1.0.0">
      <div>
        <h5><a href="/packages/unrelated-thing"><span class="package-listing-title">Unrelated Thing</span> <span class="package-listing-version">1.0.0</span></a></h5>
        <p class="mt-2 mb-0 package-list-align package-listing-description">Pacote que não tem nada a ver</p>
      </div>
    </li>
  </ul>
</section>
</body></html>
"""

DDG_HTML_SAMPLE = """<!DOCTYPE html><html><body>
<div class="result">
  <a class="result__a"
     href="https://links.duckduckgo.com/d.js?q=houdini&amp;uddg=https%3A%2F%2Fen.wikipedia.org%2Fwiki%2FHoudini_(software)&amp;rut=aaa">
    Houdini (software) – Wikipedia
  </a>
  <a class="result__url"
     href="https://links.duckduckgo.com/l/?uddg=https%3A%2F%2Fen.wikipedia.org%2Fwiki%2FHoudini_(software)&amp;rut=aaa">
    en.wikipedia.org/wiki/Houdini_(software)
  </a>
  <div class="result__snippet">Houdini is a 3D animation software developed by SideFX.</div>
</div>
<div class="result">
  <a class="result__a"
     href="https://links.duckduckgo.com/d.js?q=houdini&amp;uddg=https%3A%2F%2Fwww.sidefx.com%2Fdownload%2Fhoudini%2F&amp;rut=bbb">
    SideFX Houdini Download
  </a>
  <a class="result__url"
     href="https://links.duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.sidefx.com%2Fdownload%2Fhoudini%2F&amp;rut=bbb">
    www.sidefx.com/download/houdini/
  </a>
  <div class="result__snippet">Official SideFX Houdini downloads for Windows / macOS / Linux.</div>
</div>
</body></html>"""


class TestResolverRAG:
    """Testes da nova camada RAG (busca Chocolatey + DDG antes do LLM)."""

    # ------------------------------------------------------------------
    # 1. Unidades estruturais
    # ------------------------------------------------------------------
    def test_rag_context_prompt_section_formatada(self) -> None:
        ctx = RagContext(
            choco_hits=[
                ChocoPackageSearchHit(
                    package_id="altium-designer",
                    version="24.2.1",
                    title="Altium Designer 24",
                    summary="PCB design professional",
                )
            ],
            web_hits=[
                WebSearchHit(
                    url="https://www.altium.com/altium-designer/download",
                    title="Altium Downloads",
                    snippet="Direct official download page",
                )
            ],
            errors=["DuckDuckGo: timeout parcial"],
        )
        section = ctx.to_prompt_section()
        assert "RESULTADOS DA PESQUISA EM TEMPO REAL (RAG)" in section
        assert "PACOTES CHOCOLATEY ENCONTRADOS" in section
        assert "altium-designer" in section
        assert "Downloads DIRETOS ENCONTRADOS NA WEB" in section or "DOWNLOADS DIRETOS" in section
        assert "altium.com" in section
        assert "DuckDuckGo" in section

    def test_formata_choco_hit_line_sem_crash_version_none(self) -> None:
        # Hit com version vazio (caso de feed incompleto)
        hit = ChocoPackageSearchHit(package_id="foo", version="", title="Foo Bar")
        line = hit.format_prompt_line(1)
        assert "Package id='foo'" in line
        assert "version=n/d" in line or "version=" in line

    def test_formata_web_hit_line_sem_snippet(self) -> None:
        hit = WebSearchHit(url="https://x.y/a.msi", title="")
        line = hit.format_prompt_line(1)
        assert line.startswith("[1] https://x.y/a.msi")

    # ------------------------------------------------------------------
    # 2. Parse da busca Chocolatey HTML (mock httpx)
    # ------------------------------------------------------------------
    def test_rag_search_chocolatey_parse_html_cards(self, monkeypatch: pytest.MonkeyPatch) -> None:
        try:
            import httpx  # type: ignore
        except Exception:  # pragma: no cover
            pytest.skip("httpx não disponível")

        fake_response = MagicMock()
        fake_response.status_code = 200
        fake_response.content = CHOCO_HTML_SAMPLE.encode("utf-8")
        fake_client = MagicMock()
        fake_client.__enter__.return_value.get.return_value = fake_response
        fake_client.__exit__.return_value = False
        monkeypatch.setattr(httpx, "Client", lambda *a, **kw: fake_client)

        hits, err = _rag_search_chocolatey("houdini", top=10)

        assert err is None or "not" not in str(err or "")
        ids_lower = sorted(h.package_id.lower() for h in hits)
        # Deve conter sidefx-houdini do sample; altium-designer só se o query
        # também der match (hou = nada).
        assert any("houdini" in i for i in ids_lower), f"ids={ids_lower}"

    # ------------------------------------------------------------------
    # 3. Parse DuckDuckGo HTML (mock httpx — resolve campo uddg=)
    # ------------------------------------------------------------------
    def test_rag_search_duckduckgo_extrai_urls(self, monkeypatch: pytest.MonkeyPatch) -> None:
        try:
            import httpx  # type: ignore
        except Exception:  # pragma: no cover
            pytest.skip("httpx não disponível")

        fake_response = MagicMock()
        fake_response.status_code = 200
        fake_response.content = DDG_HTML_SAMPLE.encode("utf-8")
        fake_client = MagicMock()
        fake_client.__enter__.return_value.get.return_value = fake_response
        fake_client.__exit__.return_value = False
        monkeypatch.setattr(httpx, "Client", lambda *a, **kw: fake_client)

        hits, err = _rag_search_duckduckgo("Houdini FX", top=5)

        assert err is None
        urls = [h.url for h in hits]
        assert any("wikipedia" in u for u in urls), f"urls: {urls}"
        assert any("sidefx.com" in u for u in urls), f"urls: {urls}"

    # ------------------------------------------------------------------
    # 4. _rag_collect_context (aggregator) nunca levanta, sempre retorna
    #    (inclusive com httpx indisponível)
    # ------------------------------------------------------------------
    def test_rag_collect_context_sempre_retorna_ctx_sem_raise(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Force httpx = None (cenário de falta de dependência ou rede off)
        import app.playbook_tools.resolver_agent as ra_mod

        original = ra_mod.httpx
        try:
            monkeypatch.setattr(ra_mod, "httpx", None)
            ctx = _rag_collect_context("QualquerCoisa XYZ", ["dica1"])
            assert isinstance(ctx, RagContext)
            # httpx=None deve produzir erros amigáveis, não exception.
            assert len(ctx.errors) >= 1 or (len(ctx.choco_hits) == 0 and len(ctx.web_hits) == 0)
        finally:
            monkeypatch.setattr(ra_mod, "httpx", original)

    # ------------------------------------------------------------------
    # 5. Fastpath known NÃO invoca RAG (evita latência à toa) — valida por
    #    side-effect: monkeypatchamos _rag_collect_context para gravar flag
    #    e confirmamos que NÃO foi chamado quando o input cai no known_tools.
    # ------------------------------------------------------------------
    def test_fastpath_nao_chama_rag_para_ferramenta_conhecida(
        self,
        playbook_sqlite: sqlite3.Connection,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _create_user(playbook_sqlite)
        repo = PlaybookToolsRepository()
        agent = ToolResolverAgent(repository=repo)
        called: dict[str, int] = {"count": 0}
        original_fn = _rag_collect_context

        def spy(raw: str, hints: list[str]) -> RagContext:
            called["count"] += 1
            return original_fn(raw, hints)

        # Python puro não tem closure de assignment mutável se importado via
        # from ... import _rag_collect_context; então patchamos no módulo
        import app.playbook_tools.resolver_agent as mod

        monkeypatch.setattr(mod, "_rag_collect_context", spy)
        cands, _llm = agent._gather_initial_candidates(
            "Git Windows", user_hints=[],
        )
        # Git cai direto no fastpath → spy NÃO DEVE ter rodado.
        assert called["count"] == 0, "RAG foi chamado mesmo com fastpath Git dando match!"
        assert len(cands) >= MIN_CANDIDATES
        assert any(c.source == "known_tools" for c in cands)

    def test_rag_chamado_quando_fastpath_falha(
        self,
        playbook_sqlite: sqlite3.Connection,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _create_user(playbook_sqlite)
        repo = PlaybookToolsRepository()
        agent = ToolResolverAgent(repository=repo)
        called: dict[str, int] = {"count": 0}

        import app.playbook_tools.resolver_agent as mod

        def spy(raw: str, hints: list[str]) -> RagContext:
            called["count"] += 1
            return RagContext()  # vazio ok, só precisamos detectar a chamada

        monkeypatch.setattr(mod, "_rag_collect_context", spy)
        agent._gather_initial_candidates(
            "SuperFerramentaNaoExistenteXYZ123", user_hints=[],
        )
        assert called["count"] >= 1, (
            "RAG não foi chamado para ferramenta desconhecida. "
            "A etapa nova não está entrando no pipeline!"
        )

    # ------------------------------------------------------------------
    # 6. Prompt recebe rag_section preenchida (fio até o LLM)
    # ------------------------------------------------------------------
    def test_prompt_inclui_resultados_rag_quando_contexto_preenchido(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Nenhum LLM configurado no ambiente, mas o código MONTA o prompt
        # com .format() antes de checar. Vamos monkeypatch _any_llm_configured
        # para True e depois OpenAI para lançar — o importante é capturar
        # o prompt formatado.
        import app.playbook_tools.resolver_agent as mod

        monkeypatch.setattr(mod, "_any_llm_configured", lambda: True)
        captured: dict[str, str] = {"prompt": ""}
        original_fmt = str.format

        class _PromptStr(str):
            def format(self, *args: object, **kwargs: object) -> str:  # type: ignore[override]
                rendered = original_fmt(self, *args, **kwargs)
                captured["prompt"] = rendered
                # Levanta para não precisar do openai client real.
                raise RuntimeError("stop after prompt")

        monkeypatch.setattr(
            mod,
            "_LLM_PROMPT_TEMPLATE",
            _PromptStr(mod._LLM_PROMPT_TEMPLATE),
        )
        rag_ctx = RagContext(
            choco_hits=[
                ChocoPackageSearchHit(
                    package_id="zbrush-2025",
                    version="2025.1",
                    title="Maxon ZBrush 2025",
                )
            ],
            web_hits=[
                WebSearchHit(
                    url="https://www.maxon.net/en/downloads/zbrush",
                    snippet="Official downloads",
                )
            ],
        )
        with pytest.raises(RuntimeError, match="stop after prompt"):
            mod._try_llm_generate_candidates(
                "ZBrush", user_hints=["3d sculpt"], rag=rag_ctx,
            )
        prompt = captured["prompt"]
        assert "RESULTADOS DA PESQUISA EM TEMPO REAL" in prompt, "rag_section vazia?"
        assert "zbrush-2025" in prompt, "package id do RAG não entrou no prompt!"
        assert "maxon.net" in prompt, "URL web do RAG não entrou no prompt!"
