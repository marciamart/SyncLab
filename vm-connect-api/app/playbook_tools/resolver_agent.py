from __future__ import annotations

import json
import logging
import os
import html as _html
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Optional
from urllib.parse import quote_plus, urlparse, parse_qs, unquote

try:  # pragma: no cover - stdlib, sempre presente
    import xml.etree.ElementTree as ET
except Exception:  # pragma: no cover
    ET = None  # type: ignore


try:
    import httpx  # type: ignore
except Exception:  # pragma: no cover - httpx deve estar em requirements
    httpx = None  # type: ignore

from app.eval_mode import record_llm_usage, usage_from_payload
from app.playbook_tools.known_tools import try_resolve_known_tool, entry_to_create, KnownToolEntry
from app.playbook_tools.repository import PlaybookToolsRepository
from app.playbook_tools.schemas import (
    InstallMethod,
    PlaybookEnvVarCreate,
    PlaybookToolUpdate,
    PlaybookEnvVarUpdate,
    PlaybookToolResponse,
)

logger = logging.getLogger(__name__)

LLM_TIMEOUT_S = 45
HTTP_TIMEOUT_S = 12
MIN_CANDIDATES = 5
MAX_LLM_CANDIDATES = 5
# 50KB. Instaladores reais raramente são menores; páginas de erro HTML são muito
# menores que isso. Antes era 100KB e descartava binários pequenos legítimos
# (jq.exe, ferramentas CLI single-file).
SANDBOX_MIN_CONTENT_LENGTH = 50_000
# Espera entre tentativas ao repositório Chocolatey (backoff exponencial):
# 0.7s → 1.4s → 2.8s. Sem isso as 3 tentativas batiam no mesmo rate limit.
_BACKOFF_BASE_S = 0.7
CHOCO_SHIM_DIR = r"C:\ProgramData\chocolatey\bin"
DEFAULT_INSTALL_ROOT = r"C:\SyncLab"
HTTP_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36 SyncLab/1.0"
)

# Content-types que indicam binário real (e não uma página HTML de erro).
_BINARY_CONTENT_TYPES = (
    "application/octet-stream",
    "application/x-msdownload",
    "application/x-msdos-program",
    "application/x-dosexec",
    "application/exe",
    "application/x-msi",
    "application/x-ole-storage",
    "application/zip",
    "application/x-zip-compressed",
    "application/x-zip",
    "binary/octet-stream",
    "application/vnd.microsoft.portable-executable",
)

_LLM_PROMPT_TEMPLATE = """Você é um especialista em automação de laboratórios Windows com Ansible + Chocolatey + MSI/ZIP portable.

O usuário quer instalar um software em máquinas Windows 10/11 amd64.

INFORMAÇÕES FORNECIDAS:
- Nome bruto digitado pelo usuário: "{raw_input}"
- Dicas do usuário: {user_hints}
- Ambiente alvo: Windows 11 Pro 64-bit, OpenSSH Server, Ansible com ansible.windows, shell PowerShell, Admin elevado.
- Restrição importante: instalações QUIET / SILENCIOSAS, sem reboot obrigatório.

SUA TAREFA: gerar EXATAMENTE 5 CANDIDATOS DE INSTALAÇÃO ORDENADOS POR PRIORIDADE.
Prioridade dos métodos (maior → menor):
  1. Chocolatey package (`install_method=chocolatey`) — MELHOR. SEMPRE TENTE PRIMEIRO.
  2. Instalador MSI oficial silencioso (`install_method=msi`)
  3. Arquivo ZIP portable oficial (não precisa de instalador) (`install_method=zip`)
  4. Instalador EXE oficial (`install_method=exe`)
  5. Variação do mesmo método com outra versão/pacote (para sempre chegar a 5).

REGRA DE OURO: os dados da seção RAG (no fim deste prompt) são a ÚNICA fonte confiável.
Você NÃO tem conhecimento atualizado sobre versões e URLs — se inventar, o sandbox
descarta o candidato e o usuário fica sem a ferramenta.

PARA CADA CANDIDATO, preencha TODOS os campos OBRIGATÓRIOS (não deixe NENHUM null quando o método exigir):
{{
  "order": 0,
  "install_method": "chocolatey | zip | msi | exe",
  "display_name": "Nome legível p/ UI (ex: Python 3.11)",
  "version": "3.11.8",
  "package_name": "Apenas se método=chocolatey. DEVE ser um dos package_id listados na seção RAG.",
  "download_url": "Apenas se método=zip/msi/exe. URL DIRETA TERMINANDO EM .zip / .msi / .exe, NÃO página HTML. Deve ser um dos URLs listados na seção RAG (ou um URL do MESMO domínio oficial listado lá).",
  "install_path": "Apenas se método=zip/msi/exe. Pasta alvo EM C:\\ (ex: C:\\Python311, C:\\SyncLab\\blender). NUNCA deixe null.",
  "binary_path": "CAMINHO COMPLETO OBRIGATÓRIO DO EXECUTÁVEL PARA VALIDAÇÃO FINAL (ex: C:\\Python311\\python.exe). NUNCA null, NUNCA relativo, SEMPRE com .exe/.cmd/.bat no final.",
  "env_vars": [
    {{ "name": "JAVA_HOME", "value": "C:\\Java\\jdk-19", "scope": "Machine", "add_to_path": false }}
  ],
  "install_args": "/quiet /norestart ... (null se não precisar)"
}}

RETORNO: APENAS um JSON válido, sem ```markdown```, sem explicações, SEMPRE no formato:
{{
  "parsed": {{ "software_nome": "...", "versao_desejada": "...", "arquitetura": "x86_64" }},
  "candidates": [
    {{ candidato_0_order_0 }},
    {{ candidato_1_order_1 }},
    {{ candidato_2_order_2 }},
    {{ candidato_3_order_3 }},
    {{ candidato_4_order_4 }}
  ]
}}
- SEMPRE 5 candidatos no array, nem 4 nem 6. Se faltar método, repita o melhor trocando a versão/pacote.

Regras CRÍTICAS para não falhar no sandbox HTTP:
1. binary_path é SEMPRE OBRIGATÓRIO em TODOS os candidatos. Nunca deixe null.
2. Para install_method=chocolatey: package_name é OBRIGATÓRIO e SÓ pode ser um package_id
   que aparece na seção RAG. Se você não souber o caminho real do executável, use a
   convenção do shim do Chocolatey: "C:\\ProgramData\\chocolatey\\bin\\<package_id>.exe".
3. Para install_method=zip/msi/exe: os 3 são OBRIGATÓRIOS e NÃO PODEM SER null: download_url, install_path, binary_path.
4. download_url SEMPRE deve começar com https:// e terminar com a extensão CORRETA do método.
   NÃO USE páginas HTML (ex: NÃO use https://www.python.org/downloads/). USE links DIRETOS para arquivos binários.
5. Em ambientes Windows da UFC / laboratórios educacionais, prefira instalar EM C:\\
   (ex: C:\\Ruby32, C:\\SyncLab\\blender) em vez de Program Files.
6. Diversifique: NÃO repita o mesmo package_name/download_url em todos os 5 candidatos.
   Cada candidato descartado pelo sandbox só custa 1 tentativa — os outros continuam concorrendo.

{rag_section}
"""


_LLM_REPAIR_PROMPT_TEMPLATE = """Você é o mesmo especialista em automação Windows/Ansible da etapa anterior.

Os candidatos que você (ou a busca automática) gerou para "{raw_input}" FORAM TODOS
REPROVADOS pelo sandbox de validação HTTP. Abaixo está o motivo exato de cada um:

{failures}

COMO O SANDBOX VALIDA (para você não repetir o erro):
- install_method=chocolatey → consulta https://community.chocolatey.org/api/v2/Packages()?$filter=Id eq '<package_name>'
  e exige pelo menos um <entry> na resposta. package_name INEXISTENTE = reprovado.
- install_method=zip/msi/exe → HEAD/GET no download_url seguindo redirects; exige
  arquivo binário real (extensão correta OU content-type binário) e tamanho > 50KB.
  Página HTML de download = reprovado.

SUA TAREFA AGORA: gerar 5 NOVOS candidatos, DIFERENTES dos que falharam, corrigindo
os erros apontados. Use SOMENTE package_id / URLs da seção RAG abaixo.
Se todos os package_id da lista RAG já falharam, priorize os métodos zip/msi/exe
usando os URLs de download direto da lista.

Retorne APENAS o mesmo JSON da etapa anterior:
{{
  "parsed": {{ "software_nome": "...", "versao_desejada": "...", "arquitetura": "x86_64" }},
  "candidates": [ {{...}}, {{...}}, {{...}}, {{...}}, {{...}} ]
}}

Campos obrigatórios por candidato: order, install_method, display_name, version,
package_name (chocolatey) OU download_url+install_path (zip/msi/exe), binary_path (SEMPRE).

{rag_section}
"""


# ---------------------------------------------------------------------------
# Normalização de query (a busca falha quando o usuário digita versão junto)
# ---------------------------------------------------------------------------
# "postgresql 16", "houdini fx 19.5", "Visual Studio Community 2022" precisam
# virar "postgresql", "houdini fx", "visual studio" — senão a busca do
# Chocolatey (que casa por Id/Title) retorna ZERO resultados.
_VERSION_TOKEN_RE = re.compile(r"^v?\d+(?:[._-]\d+)*[a-z]?$", re.IGNORECASE)
_NOISE_TOKENS = {
    "windows", "win", "win32", "win64", "x64", "x86", "amd64", "64", "32",
    "bit", "bits", "64bit", "32bit", "latest", "ultima", "última", "nova",
    "download", "baixar", "instalar", "install", "installer", "setup",
    "versao", "versão", "version", "para", "for", "de", "do", "da", "em",
    "no", "na", "o", "a", "e", "the", "software", "programa", "app",
}


def _tokenize_query(raw: str) -> list[str]:
    return [t for t in re.split(r"[^0-9A-Za-z+#.]+", (raw or "").lower()) if t]


def _significant_tokens(raw: str) -> list[str]:
    """Tokens que realmente identificam a ferramenta (sem versão nem ruído)."""
    out: list[str] = []
    for tok in _tokenize_query(raw):
        if _VERSION_TOKEN_RE.match(tok):
            continue
        if tok in _NOISE_TOKENS:
            continue
        if len(tok) < 2:
            continue
        out.append(tok)
    return out


def _query_variants(raw: str) -> list[str]:
    """Variações da query, da mais específica para a mais genérica.

    Ex: "postgresql 16" -> ["postgresql 16", "postgresql"]
        "Houdini FX 19.5" -> ["Houdini FX 19.5", "houdini fx", "houdini"]
    """
    variants: list[str] = []

    def _add(value: str) -> None:
        v = (value or "").strip()
        if not v:
            return
        if v.lower() in {x.lower() for x in variants}:
            return
        variants.append(v)

    _add(raw)
    sig = _significant_tokens(raw)
    if sig:
        _add(" ".join(sig))
        _add(sig[0])
    return variants


def _safe_slug(raw: str, *, fallback: str = "tool") -> str:
    tokens = _significant_tokens(raw) or _tokenize_query(raw)
    slug = "".join(tokens[:2]) if tokens else ""
    slug = re.sub(r"[^a-z0-9]+", "", slug.lower())
    return slug or fallback


def _looks_related(raw_input: str, *texts: Optional[str]) -> bool:
    """O candidato tem alguma relação com o que o usuário digitou?

    Compara por tokens e também por forma "colada" (o usuário digita
    "VS Code" e o pacote é "vscode"; digita "kubernetes cli" e o pacote é
    "kubernetes-cli"). Serve para não instalar silenciosamente um software
    completamente diferente do pedido.
    """
    tokens = _significant_tokens(raw_input)
    if not tokens:
        return True
    joined = "".join(tokens)
    # O sinal tem que vir do token MAIS DISTINTIVO (o mais longo), não de
    # qualquer token: casar por "cli" fazia "kubernetes cli" aceitar
    # "kyverno-cli", "tanzu-cli" e qualquer outro CLI do repositório.
    key_token = max(tokens, key=len)
    for text in texts:
        if not text:
            continue
        haystack = re.sub(r"[^a-z0-9]+", "", text.lower())
        if not haystack:
            continue
        if joined and joined in haystack:
            return True
        if key_token in haystack:
            return True
    return False


def _choco_shim_path(package_id: str) -> str:
    """Caminho convencional do shim que o Chocolatey cria em C:\\ProgramData.

    Não é garantido para pacotes GUI, mas é MUITO melhor que "C:\\dummy.exe":
    o playbook usa este caminho apenas como teste de idempotência (`creates:`)
    e na validação final.
    """
    base = (package_id or "tool").strip().lower()
    for suffix in (".install", ".portable", ".commandline", ".app"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
    base = re.sub(r"[^a-z0-9._-]+", "", base) or "tool"
    return f"{CHOCO_SHIM_DIR}\\{base}.exe"


def _default_install_path(raw_input: str) -> str:
    return f"{DEFAULT_INSTALL_ROOT}\\{_safe_slug(raw_input)}"


def _url_filename(url: str) -> str:
    path = urlparse(url or "").path
    name = path.rsplit("/", 1)[-1] if path else ""
    return unquote(name)


def _method_from_url(url: str) -> Optional[InstallMethod]:
    """Descobre o install_method pela extensão do PATH do URL (ignora query string)."""
    path = urlparse(url or "").path.lower()
    if path.endswith(".zip"):
        return InstallMethod.ZIP
    if path.endswith(".msi"):
        return InstallMethod.MSI
    if path.endswith(".exe"):
        return InstallMethod.EXE
    return None


# ---------------------------------------------------------------------------
# RAG: resultado de fontes ao vivo
# ---------------------------------------------------------------------------
@dataclass
class ChocoPackageSearchHit:
    """Resultado de uma busca no repositório Chocolatey Community."""
    package_id: str
    version: str
    title: str
    summary: str = ""
    # Onde a query casou: "id" e "title" são sinais fortes; "summary" é fraco
    # (o pacote só cita a ferramenta na descrição) e "" significa que veio do
    # ranking do próprio site, sem casar com nenhum token nosso.
    matched_on: str = ""

    @property
    def is_strong_match(self) -> bool:
        return self.matched_on in ("id", "title")

    def format_prompt_line(self, rank: int) -> str:
        parts: list[str] = [f"[{rank}]"]
        parts.append(f"Package id='{self.package_id}'")
        parts.append(f"version={self.version or 'n/d'}")
        if not self.is_strong_match:
            parts.append(
                "!!RELEVÂNCIA BAIXA: este pacote só apareceu na busca por citação "
                "na descrição — provavelmente NÃO é o software pedido!!"
            )
        if self.title and self.title.lower() != self.package_id.lower():
            title_clean = re.sub(r"\s+", " ", self.title).strip()
            if len(title_clean) > 140:
                title_clean = title_clean[:137] + "..."
            parts.append(f"title='{title_clean}'")
        if self.summary:
            summary_clean = re.sub(r"\s+", " ", _html.unescape(self.summary or "")).strip()
            if len(summary_clean) > 200:
                summary_clean = summary_clean[:197] + "..."
            parts.append(f"summary='{summary_clean}'")
        return " ".join(parts)


@dataclass
class WebSearchHit:
    url: str
    title: str = ""
    snippet: str = ""

    @property
    def is_direct_download(self) -> bool:
        return _method_from_url(self.url) is not None

    def format_prompt_line(self, rank: int) -> str:
        parts = [f"[{rank}] {self.url}"]
        if self.is_direct_download:
            parts.append(" | DOWNLOAD DIRETO")
        if self.title:
            t = re.sub(r"\s+", " ", self.title).strip()
            if len(t) > 120:
                t = t[:117] + "..."
            parts.append(f" | title='{t}'")
        if self.snippet:
            s = re.sub(r"\s+", " ", _html.unescape(self.snippet or "")).strip()
            if len(s) > 220:
                s = s[:217] + "..."
            parts.append(f" | snippet='{s}'")
        return "".join(parts)


@dataclass
class RagContext:
    """Resultado agregado de toda a busca antes de chamar o LLM."""
    choco_hits: list[ChocoPackageSearchHit] = field(default_factory=list)
    web_hits: list[WebSearchHit] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not self.choco_hits and not self.web_hits

    def to_prompt_section(self) -> str:
        lines: list[str] = []
        lines.append(
            f"RESULTADOS DA PESQUISA EM TEMPO REAL (RAG) — coletados em "
            f"{datetime.utcnow().strftime('%Y-%m-%d')}:"
        )
        lines.append("")
        if self.choco_hits:
            lines.append("── PACOTES CHOCOLATEY ENCONTRADOS (use APENAS os package_id ABAIXO):")
            for i, hit in enumerate(self.choco_hits, 1):
                lines.append("  " + hit.format_prompt_line(i))
            lines.append("  REGRA: package_name SÓ pode ser UM DOS package_id acima. NÃO invente!")
            lines.append(
                "  REGRA 2: se NENHUM package_id acima for realmente o software que o "
                "usuário pediu (principalmente os marcados RELEVÂNCIA BAIXA), NÃO use "
                "install_method=chocolatey. Instalar o pacote errado é pior que falhar: "
                "use msi/zip/exe, ou devolva um array 'candidates' vazio."
            )
            lines.append("")
        else:
            lines.append(
                "── PACOTES CHOCOLATEY: Nenhum encontrado para esta busca. "
                "NÃO use install_method=chocolatey (o sandbox vai reprovar); "
                "use os métodos msi / zip / exe com os URLs listados abaixo."
            )
            lines.append("")
        if self.web_hits:
            lines.append("── DOWNLOADS DIRETOS ENCONTRADOS NA WEB (APENAS estes URLs):")
            for i, hit in enumerate(self.web_hits, 1):
                lines.append("  " + hit.format_prompt_line(i))
            lines.append("  REGRA: download_url SÓ pode ser UM DOS URLs acima. Não invente!")
            lines.append(
                "  Os marcados 'DOWNLOAD DIRETO' já apontam para um arquivo binário e "
                "são os únicos que passam no sandbox sem ajuste."
            )
            lines.append("")
        else:
            lines.append(
                "── DOWNLOADS DIRETOS: Nenhum URL de arquivo encontrado. "
                "Priorize install_method=chocolatey."
            )
            lines.append("")
        if self.errors:
            lines.append("── AVISOS / ERROS DAS BUSCAS:")
            for err in self.errors:
                lines.append("  • " + err)
            lines.append("")
        lines.append(
            "FIM DOS RESULTADOS RAG. Use apenas os dados acima; qualquer valor "
            "inventado é reprovado pelo sandbox."
        )
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# RAG helpers buscas
# ---------------------------------------------------------------------------
def _xml_local_name(tag: str) -> str:
    """Remove o namespace Atom {http://www.w3.org/2005/Atom}entry → entry."""
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _scrape_choco_search_page(
    query: str, timeout_s: int, *, attempts: int = 3
) -> list[ChocoPackageSearchHit]:
    """Scrape de uma única página de busca do Chocolatey Community.

    Repete em erro de rede / rate limit: uma única falha aqui zerava toda a
    camada RAG e o agente reportava "não encontrei nada" para uma ferramenta
    que existe no repositório.
    """
    results: list[ChocoPackageSearchHit] = []
    if httpx is None:
        return results
    url = (
        "https://community.chocolatey.org/packages?"
        f"q={quote_plus(query)}&sortOrder=relevance"
    )
    content = ""
    for attempt in range(max(1, attempts)):
        try:
            with httpx.Client(
                timeout=timeout_s * (attempt + 1), follow_redirects=True
            ) as client:
                r = client.get(
                    url,
                    headers=_http_client_headers(
                        extra={"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
                    ),
                )
                if r.status_code in (429, 500, 502, 503, 504):
                    logger.info(
                        "[rag-choco] HTTP %s em '%s' (tentativa %d/%d)",
                        r.status_code, query, attempt + 1, attempts,
                    )
                    time.sleep(_BACKOFF_BASE_S * (2 ** attempt))
                    continue
                if not (200 <= r.status_code < 300):
                    return []
                content = (r.content or b"").decode("utf-8", errors="replace")
                break
        except Exception as exc:  # pragma: no cover - network errors
            logger.debug("[rag-choco] page %s erro: %s", url, exc)
            time.sleep(_BACKOFF_BASE_S * (2 ** attempt))
    if not content:
        return []
    # Cada pacote = um card delimitado por
    # <li class="package-listing" data-package-id="…" data-package-version="…">
    # até o próximo <li class="package-listing".
    cards = list(re.finditer(
        r"""<li\b[^>]*class\s*=\s*["'][^"']*package-listing[^"']*["'][^>]*>""",
        content,
        re.IGNORECASE,
    ))
    chunks: list[str] = []
    for i, cm in enumerate(cards):
        start = cm.start()
        end = cards[i + 1].start() if i + 1 < len(cards) else start + 6000
        chunks.append(content[start:end])
    seen_pids: set[str] = set()
    for chunk in chunks:
        pid = ""
        version = ""
        title = ""
        summary = ""
        m = re.search(r"""data-package-id\s*=\s*["']([^"']+)["']""", chunk, re.IGNORECASE)
        if m:
            pid = _html.unescape(m.group(1)).strip()
        m2 = re.search(r"""data-package-version\s*=\s*["']([^"']+)["']""", chunk, re.IGNORECASE)
        if m2:
            version = _html.unescape(m2.group(1)).strip()
        t = re.search(
            r"""<span\b[^>]*class\s*=\s*["'][^"']*package-listing-title[^"']*["'][^>]*>(.*?)</span>""",
            chunk, re.DOTALL | re.IGNORECASE,
        )
        if t:
            title = _html.unescape(re.sub(r"<[^>]+>", "", t.group(1))).strip()
        if not version:
            vv = re.search(
                r"""<span\b[^>]*class\s*=\s*["'][^"']*package-listing-version[^"']*["'][^>]*>(.*?)</span>""",
                chunk, re.DOTALL | re.IGNORECASE,
            )
            if vv:
                version = _html.unescape(re.sub(r"<[^>]+>", "", vv.group(1))).strip()
        d = re.search(
            r"""<p\b[^>]*class\s*=\s*["'][^"']*package-listing-description[^"']*["'][^>]*>(.*?)</p>""",
            chunk, re.DOTALL | re.IGNORECASE,
        )
        if d:
            summary = _html.unescape(re.sub(r"<[^>]+>", "", d.group(1))).strip()
        if not pid:
            fpid = re.search(
                r"""href=["']/packages/([A-Za-z0-9_.-]+)(?:/[^"']*)?["']""", chunk, re.IGNORECASE
            )
            if fpid:
                pid = _html.unescape(fpid.group(1)).strip()
        if not pid:
            continue
        pk = pid.lower()
        if pk in seen_pids:
            continue
        seen_pids.add(pk)
        title = re.sub(r"\s+", " ", title or pid)[:140]
        summary = re.sub(r"\s+", " ", summary or "")[:200]
        version = re.sub(r"\s+", " ", version or "")[:40]
        results.append(
            ChocoPackageSearchHit(package_id=pid, version=version, title=title, summary=summary)
        )
    return results


def _rank_choco_hits(
    hits: list[ChocoPackageSearchHit], query: str
) -> list[ChocoPackageSearchHit]:
    """Ranqueia por sobreposição de tokens (não por substring da frase inteira).

    O filtro antigo exigia que a frase inteira ('postgresql 16') fosse substring
    do package_id — o que descartava 100% dos resultados de qualquer busca com
    mais de uma palavra.
    """
    tokens = _significant_tokens(query) or _tokenize_query(query)
    if not tokens:
        return list(hits)
    scored: list[tuple[int, str, ChocoPackageSearchHit]] = []
    for hit in hits:
        pid = hit.package_id.lower()
        title = (hit.title or "").lower()
        summary = (hit.summary or "").lower()
        score = 0
        matched_on = ""
        for tok in tokens:
            if pid == tok:
                score += 100
                matched_on = "id"
            elif pid.startswith(tok):
                score += 60
                matched_on = "id"
            elif tok in pid:
                score += 40
                matched_on = "id"
            if tok in title:
                score += 20
                matched_on = matched_on or "title"
            if tok in summary:
                score += 5
                matched_on = matched_on or "summary"
        if score <= 0:
            continue
        # Prefere o pacote "principal" às variantes .install/.portable
        if pid.endswith((".install", ".portable", ".commandline", ".app")):
            score -= 15
        hit.matched_on = matched_on
        scored.append((score, pid, hit))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [hit for _, _, hit in scored]


def _rag_search_chocolatey(
    query: str, *, top: int = 10, timeout_s: int = HTTP_TIMEOUT_S
) -> tuple[list[ChocoPackageSearchHit], Optional[str]]:
    """Busca ao vivo no Chocolatey Community.

    O endpoint OData /api/v2/Packages() do Chocolatey NÃO suporta $search (retorna
    HTTP 400), então a fonte usada é o scrape da página de busca HTML pública,
    que já ranqueia por relevância.

    A busca é feita em CASCATA sobre as variações da query
    (`_query_variants`): "postgresql 16" → "postgresql 16" → "postgresql".
    Sem isso, qualquer nome com versão junto retorna zero resultados.
    """
    out: list[ChocoPackageSearchHit] = []
    if httpx is None:
        return out, "httpx não disponível"
    q = (query or "").strip()
    if not q:
        return out, "query vazia"

    fallback_hits: list[ChocoPackageSearchHit] = []
    for variant in _query_variants(q):
        raw_hits = _scrape_choco_search_page(variant, timeout_s)
        if not raw_hits:
            continue
        if not fallback_hits:
            fallback_hits = raw_hits
        ranked = _rank_choco_hits(raw_hits, q)
        if ranked:
            return ranked[:top], None
    if fallback_hits:
        # A busca retornou algo, mas nada casou com os tokens. Devolvemos assim
        # mesmo (o ranking do próprio Chocolatey já é relevante) e deixamos o
        # sandbox/LLM decidir.
        return fallback_hits[:top], None
    return [], f"Chocolatey: nenhum pacote encontrado para '{q}'."


_DDG_ENDPOINTS = (
    "https://html.duckduckgo.com/html/",
    "https://lite.duckduckgo.com/lite/",
)


def _ddg_fetch(
    query: str, timeout_s: int, top: int, *, endpoint: str = _DDG_ENDPOINTS[0]
) -> tuple[list[WebSearchHit], Optional[str]]:
    """Uma requisição ao mirror HTML do DuckDuckGo."""
    out: list[WebSearchHit] = []
    if httpx is None:
        return out, "httpx não disponível"
    try:
        with httpx.Client(timeout=timeout_s, follow_redirects=True) as client:
            r = client.get(
                endpoint,
                params={"q": query, "s": "0"},
                headers=_http_client_headers(extra={
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Referer": "https://duckduckgo.com/",
                }),
            )
            # 202 = desafio anti-bot do DDG: vem HTML sem nenhum resultado.
            # Tratar como sucesso fazia a busca web devolver 0 hits em silêncio.
            if r.status_code == 202:
                return [], "DDG HTTP 202 (desafio anti-bot / rate limit)"
            if not (200 <= r.status_code < 300):
                return [], f"DDG HTTP {r.status_code}"
            content = (r.content or b"").decode("utf-8", errors="replace")
    except Exception as exc:
        return [], f"DDG exception: {exc}"

    seen: set[str] = set()

    def _resolve(href: str) -> Optional[str]:
        """DDG redirect URLs tem `uddg=<URL REAL ENCODED>`."""
        if "uddg=" in href:
            try:
                p = urlparse(href)
                params = parse_qs(p.query)
                if "uddg" in params and params["uddg"]:
                    target = unquote(params["uddg"][0])
                    if target.startswith(("http://", "https://")):
                        return target
            except Exception:
                pass
        if href.startswith(("http://", "https://")):
            return href
        return None

    def _add(url: str, title: str = "", snippet: str = "") -> None:
        k = url.lower().rstrip("/")
        if k in seen:
            return
        netloc = urlparse(url).netloc.lower()
        if "duckduckgo.com" in netloc:
            return
        seen.add(k)
        out.append(
            WebSearchHit(
                url=url,
                title=re.sub(r"\s+", " ", (title or "")).strip()[:140],
                snippet=re.sub(r"\s+", " ", (snippet or "")).strip()[:200],
            )
        )

    anchors = list(re.finditer(
        r"""<a\b[^>]*class\s*=\s*["'][^"']*\bresult__a\b[^"']*["'][^>]*href\s*=\s*["']([^"']+)["'][^>]*>(.*?)</a>""",
        content,
        re.DOTALL | re.IGNORECASE,
    ))
    snippets: dict[int, str] = {}
    for sm in re.finditer(
        r"""<\w+\b[^>]*class\s*=\s*["'][^"']*\bresult__snippet\b[^"']*["'][^>]*>(.*?)</\w+>""",
        content,
        re.DOTALL | re.IGNORECASE,
    ):
        snippets[sm.start()] = _html.unescape(re.sub(r"<[^>]+>", "", sm.group(1))).strip()
    url_links = list(re.finditer(
        r"""<a\b[^>]*class\s*=\s*["'][^"']*\bresult__url\b[^"']*["'][^>]*href\s*=\s*["']([^"']+)["'][^>]*>""",
        content,
        re.IGNORECASE,
    ))
    for m in anchors:
        if len(out) >= top:
            break
        href = m.group(1)
        url = _resolve(href)
        if not url:
            continue
        title_txt = _html.unescape(re.sub(r"<[^>]+>", "", m.group(2))).strip()
        snippet_txt = ""
        for pos, txt in sorted(snippets.items()):
            if pos > m.end():
                snippet_txt = txt
                break
        _add(url, title=title_txt, snippet=snippet_txt)
    if len(out) < top:
        for m in url_links:
            if len(out) >= top:
                break
            href = m.group(1)
            url = _resolve(href)
            if not url:
                continue
            _add(url, title="", snippet="")
    return out[:top], None


def _rag_search_duckduckgo(
    query: str, *, top: int = 5, timeout_s: int = HTTP_TIMEOUT_S
) -> tuple[list[WebSearchHit], Optional[str]]:
    """Busca web pública via DuckDuckGo HTML (scrape, sem chave).

    Tentamos várias formulações da query, da mais dirigida ("... download windows
    x64 .exe") para a mais simples. A query única e muito longa usada antes
    retornava zero resultados com frequência.
    """
    if httpx is None:
        return [], "httpx não disponível"
    q = (query or "").strip()
    if not q:
        return [], "query vazia"

    base = " ".join(_significant_tokens(q)) or q
    attempts = [
        f"{q} download windows x64 .exe OR .msi OR .zip",
        f"{base} official download windows 64-bit",
        f"{base} download",
        q,
    ]
    last_err: Optional[str] = None
    seen_attempts: set[str] = set()
    best: list[WebSearchHit] = []
    for endpoint in _DDG_ENDPOINTS:
        for attempt in attempts:
            key = f"{endpoint}|{attempt.lower()}"
            if key in seen_attempts:
                continue
            seen_attempts.add(key)
            hits, err = _ddg_fetch(attempt, timeout_s, top, endpoint=endpoint)
            if err:
                last_err = err
                continue
            if not hits:
                continue
            # Preferimos a tentativa que trouxe downloads diretos.
            if any(h.is_direct_download for h in hits):
                return _sort_web_hits(hits)[:top], None
            if not best:
                best = hits
        if best:
            break
    if best:
        return _sort_web_hits(best)[:top], None
    return [], last_err or f"DuckDuckGo: nenhum resultado para '{q}'."


def _rag_search_github_releases(
    query: str, *, top: int = 4, timeout_s: int = HTTP_TIMEOUT_S
) -> tuple[list[WebSearchHit], Optional[str]]:
    """Fonte #3: releases oficiais do GitHub.

    A maior parte das ferramentas novas de laboratório (CLIs, IDEs, runtimes)
    publica binários Windows como assets de release no GitHub, com URL direto
    e estável. É a fonte mais confiável que temos sem chave de API — e cobre
    justamente o caso "tecnologia nova" que o Chocolatey ainda não empacotou.
    """
    out: list[WebSearchHit] = []
    if httpx is None:
        return out, "httpx não disponível"
    q = (query or "").strip()
    if not q:
        return out, "query vazia"
    tokens = _significant_tokens(q)
    search_term = " ".join(tokens) or q

    headers = _http_client_headers(extra={"Accept": "application/vnd.github+json"})
    gh_token = _clean_env("GITHUB_TOKEN")
    if gh_token:
        headers["Authorization"] = f"Bearer {gh_token}"

    try:
        with httpx.Client(timeout=timeout_s, follow_redirects=True) as client:
            resp = client.get(
                "https://api.github.com/search/repositories",
                params={"q": search_term, "sort": "stars", "order": "desc", "per_page": 5},
                headers=headers,
            )
            if not (200 <= resp.status_code < 300):
                return [], f"GitHub HTTP {resp.status_code}"
            repos = (resp.json() or {}).get("items") or []
            for repo in repos[:3]:
                full_name = repo.get("full_name") or ""
                if not full_name:
                    continue
                # Relevância: o nome do repo precisa citar a ferramenta buscada,
                # senão instalaríamos o projeto errado.
                repo_key = full_name.lower().replace("/", " ")
                if tokens and not any(tok in repo_key for tok in tokens):
                    continue
                rel = client.get(
                    f"https://api.github.com/repos/{full_name}/releases/latest",
                    headers=headers,
                )
                if not (200 <= rel.status_code < 300):
                    continue
                data = rel.json() or {}
                tag = str(data.get("tag_name") or "")
                for asset in data.get("assets") or []:
                    url = asset.get("browser_download_url") or ""
                    name = (asset.get("name") or "").lower()
                    if not url or _method_from_url(url) is None:
                        continue
                    if any(name.endswith(ext) for ext in (".sha256", ".asc", ".sig", ".txt")):
                        continue
                    # Só binários Windows 64-bit.
                    if not any(
                        marker in name
                        for marker in ("win", "windows", "x64", "amd64", "x86_64")
                    ):
                        continue
                    if any(marker in name for marker in ("arm", "arm64", "aarch64", "x86_32", "i386")):
                        continue
                    out.append(
                        WebSearchHit(
                            url=url,
                            title=f"{full_name} {tag} — {asset.get('name') or ''}".strip(),
                            snippet=f"Release oficial no GitHub ({full_name}), tag {tag or 'n/d'}.",
                        )
                    )
                    if len(out) >= top:
                        return out, None
    except Exception as exc:
        return out, f"GitHub exception: {exc}"
    if not out:
        return [], f"GitHub: nenhum asset Windows encontrado para '{q}'."
    return out[:top], None


def _sort_web_hits(hits: list[WebSearchHit]) -> list[WebSearchHit]:
    """Downloads diretos primeiro — são os únicos aproveitáveis sem LLM."""
    return sorted(hits, key=lambda h: (0 if h.is_direct_download else 1,))


def _rag_collect_context(raw_input: str, user_hints: list[str]) -> RagContext:
    """Executa todas as buscas RAG e combina, com timeout por busca.

    Retorna SEMPRE um RagContext válido — erros ficam em `.errors` (nunca levanta exceções).
    """
    ctx = RagContext()
    # 1. Chocolatey
    try:
        hits_choco, err = _rag_search_chocolatey(raw_input, top=10)
        if err:
            ctx.errors.append(err)
        ctx.choco_hits = hits_choco
    except Exception as exc:  # pragma: no cover - RAG não pode quebrar flow
        logger.warning("[rag] Chocolatey exception: %s", exc)
        ctx.errors.append(f"Chocolatey search error: {exc}")
    # 2. GitHub Releases (fonte mais confiável de URL direto)
    web_hits: list[WebSearchHit] = []
    try:
        hits_gh, err = _rag_search_github_releases(raw_input, top=4)
        if err:
            ctx.errors.append(err)
        web_hits.extend(hits_gh)
    except Exception as exc:  # pragma: no cover
        logger.warning("[rag] GitHub exception: %s", exc)
        ctx.errors.append(f"GitHub search error: {exc}")

    # 3. DuckDuckGo HTML (best-effort: sofre com rate limit / desafio anti-bot)
    ddg_query = raw_input
    if user_hints:
        ddg_query = f"{raw_input} {' '.join(user_hints)}"
    try:
        hits_web, err = _rag_search_duckduckgo(ddg_query, top=6)
        if err:
            ctx.errors.append(f"DuckDuckGo: {err}")
        web_hits.extend(hits_web)
    except Exception as exc:  # pragma: no cover
        logger.warning("[rag] DDG exception: %s", exc)
        ctx.errors.append(f"DuckDuckGo exception: {exc}")

    seen_urls: set[str] = set()
    deduped: list[WebSearchHit] = []
    for hit in _sort_web_hits(web_hits):
        key = hit.url.lower().rstrip("/")
        if key in seen_urls:
            continue
        seen_urls.add(key)
        deduped.append(hit)
    ctx.web_hits = deduped[:8]
    return ctx


# ---------------------------------------------------------------------------
# Tipos internos
# ---------------------------------------------------------------------------
class CandidateStatus(str, Enum):
    PENDING = "pending"
    PASSED = "passed"
    FAILED = "failed"


@dataclass
class ToolCandidate:
    order: int
    install_method: InstallMethod
    display_name: str
    version: str
    package_name: Optional[str] = None
    download_url: Optional[str] = None
    install_path: Optional[str] = None
    binary_path: Optional[str] = None
    env_vars: list[PlaybookEnvVarCreate] = field(default_factory=list)
    install_args: Optional[str] = None
    source: str = "llm"
    binary_path_is_guess: bool = False
    # Atalho na Área de Trabalho após instalar (ver generator.py). True por
    # padrão; known_tools.py desliga para utilitários CLI puros.
    create_shortcut: bool = True
    # True quando nada no candidato lembra o que o usuário digitou. Não é
    # descartado (pode ser um nome comercial diferente), mas vai para o fim da
    # fila e o usuário é avisado na descrição.
    unrelated_to_request: bool = False
    # Preenchido quando o candidato é reprovado ANTES de qualquer requisição:
    # instalar software errado é pior do que reportar que não foi encontrado.
    blocked_reason: Optional[str] = None
    # A reprovação foi por falha de rede (e não porque o pacote/URL é inválido).
    transient_failure: bool = False
    # O package_id veio da listagem do próprio repositório Chocolatey, ou seja,
    # já está provado que existe. Serve de prova alternativa quando o feed OData
    # está indisponível (429/503) e não conseguimos confirmar por lá.
    existence_pre_verified: bool = False

    status: CandidateStatus = CandidateStatus.PENDING
    failure_reason: Optional[str] = None
    http_status_code: Optional[int] = None
    http_content_length: Optional[int] = None

    @property
    def required_fields_ok(self) -> bool:
        if not self.binary_path:
            return False
        if self.install_method == InstallMethod.CHOCOLATEY:
            return bool(self.package_name)
        if self.install_method in (InstallMethod.ZIP, InstallMethod.MSI, InstallMethod.EXE):
            return bool(self.download_url and self.install_path)
        return False

    @property
    def dedupe_key(self) -> tuple[str, str]:
        if self.install_method == InstallMethod.CHOCOLATEY:
            return ("chocolatey", (self.package_name or "").strip().lower())
        return (self.install_method.value, (self.download_url or "").strip().lower())


@dataclass
class ToolResolveInput:
    raw_input: str
    user_hints: list[str]
    user_id: int
    tool_id: str


@dataclass
class ToolResolveResult:
    resolved: bool
    winner_order: Optional[int]
    winner: Optional[ToolCandidate]
    all_candidates: list[ToolCandidate]
    tries: int
    final_error: Optional[str]
    llm_raw_response: Optional[str] = None
    rag_context: Optional[RagContext] = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _env_var_updates_from_creates(
    env_vars: list[PlaybookEnvVarCreate],
) -> list[PlaybookEnvVarUpdate]:
    out: list[PlaybookEnvVarUpdate] = []
    for ev in env_vars:
        out.append(
            PlaybookEnvVarUpdate(
                name=ev.name,
                value=ev.value,
                scope=ev.scope,
                add_to_path=ev.add_to_path,
            )
        )
    return out


def _truncate_description(text: Optional[str], limit: int = 512) -> Optional[str]:
    """Trunca description para respeitar max_length=512 do Pydantic schema
    (PlaybookToolUpdate.description). Retorna None se entrada vazia."""
    if not text:
        return None
    if len(text) <= limit:
        return text
    suffix = " ... [trunc]"
    return text[: limit - len(suffix)] + suffix


def _candidate_description(cand: ToolCandidate) -> str:
    """Descrição rastreável: método, origem e o que ainda precisa de revisão."""
    parts = [f"Resolvido automaticamente ({cand.source}, método {cand.install_method.value})."]
    if cand.install_method == InstallMethod.CHOCOLATEY and cand.package_name:
        parts.append(f"Pacote Chocolatey: {cand.package_name}.")
    elif cand.download_url:
        parts.append(f"Download: {cand.download_url}")
    if cand.unrelated_to_request:
        parts.append(
            "CONFIRA: o nome deste pacote não se parece com o que foi digitado — "
            "verifique se é mesmo o software desejado antes de sincronizar."
        )
    if cand.binary_path_is_guess:
        parts.append(
            "ATENÇÃO: o caminho do executável (binary_path) foi deduzido por convenção "
            "e pode precisar de ajuste manual — ele só afeta a checagem final de validação."
        )
    return " ".join(parts)


def _candidate_to_update(cand: ToolCandidate) -> PlaybookToolUpdate:
    return PlaybookToolUpdate(
        display_name=cand.display_name,
        description=_truncate_description(_candidate_description(cand)),
        version=cand.version or None,
        install_method=cand.install_method,
        package_name=cand.package_name,
        download_url=cand.download_url,
        install_path=cand.install_path,
        binary_path=cand.binary_path,
        enabled=True,
        create_shortcut=cand.create_shortcut,
        env_vars=_env_var_updates_from_creates(cand.env_vars),
    )


def _normalize_candidate(cand: ToolCandidate, raw_input: str) -> ToolCandidate:
    """Completa campos que o LLM costuma esquecer, em vez de descartar o candidato.

    O motivo mais comum de "nenhum candidato passou" era um binary_path/install_path
    ausente — dados que conseguimos deduzir com segurança a partir do resto.
    """
    if cand.install_method == InstallMethod.CHOCOLATEY:
        if cand.package_name:
            cand.package_name = cand.package_name.strip()
        if not cand.binary_path and cand.package_name:
            cand.binary_path = _choco_shim_path(cand.package_name)
            cand.binary_path_is_guess = True
    elif cand.install_method in (InstallMethod.ZIP, InstallMethod.MSI, InstallMethod.EXE):
        if cand.download_url:
            cand.download_url = cand.download_url.strip()
            # Corrige o método quando a extensão do URL contradiz o que o LLM disse.
            url_method = _method_from_url(cand.download_url)
            if url_method is not None and url_method != cand.install_method:
                cand.install_method = url_method
        if not cand.install_path:
            cand.install_path = _default_install_path(raw_input)
        if not cand.binary_path and cand.install_path:
            filename = _url_filename(cand.download_url or "")
            stem = re.sub(r"\.(zip|msi|exe)$", "", filename, flags=re.IGNORECASE)
            stem = re.sub(r"[^A-Za-z0-9._-]+", "", stem) or _safe_slug(raw_input)
            cand.binary_path = f"{cand.install_path}\\{stem}.exe"
            cand.binary_path_is_guess = True
    if cand.binary_path:
        cand.binary_path = cand.binary_path.strip()
    if not cand.display_name:
        cand.display_name = raw_input
    # A relação é medida pela IDENTIDADE do candidato (package_name / URL), nunca
    # pelo display_name: o LLM controla o display_name e chega a rotular o pacote
    # errado com o nome que o usuário pediu (ex: package 'quixelbridge' rotulado
    # como "Houdini FX"), mascarando exatamente o erro que queremos detectar.
    cand.unrelated_to_request = not _looks_related(
        raw_input, cand.package_name, cand.download_url
    )
    return cand


def _block_mismatched_candidates(
    candidates: list[ToolCandidate], raw_input: str, rag: RagContext
) -> None:
    """Bloqueia candidatos Chocolatey que claramente não são o software pedido.

    Um package_name que não lembra o pedido só é aceito quando a busca casou por
    id ou título (evidência forte) — o nome comercial pode legitimamente diferir
    ("java 19" → "openjdk19"). Sem essa checagem, pedir "houdini fx" instalava
    "quixelbridge", que aparece na busca apenas por citar Houdini na descrição.
    """
    strong_ids = {h.package_id.lower() for h in rag.choco_hits if h.is_strong_match}
    listed_ids = {h.package_id.lower() for h in rag.choco_hits}
    for cand in candidates:
        if cand.install_method != InstallMethod.CHOCOLATEY:
            continue
        if (cand.package_name or "").lower() in listed_ids:
            # Foi lido da listagem do repositório: existência já comprovada.
            cand.existence_pre_verified = True
        if not cand.unrelated_to_request:
            continue
        if (cand.package_name or "").lower() in strong_ids:
            continue
        cand.blocked_reason = (
            f"O pacote Chocolatey '{cand.package_name}' não corresponde a "
            f"'{raw_input}' e a busca não confirmou essa equivalência. "
            f"Bloqueado para não instalar o software errado."
        )


def _dedupe_candidates(candidates: list[ToolCandidate]) -> list[ToolCandidate]:
    seen: set[tuple[str, str]] = set()
    out: list[ToolCandidate] = []
    for cand in candidates:
        key = cand.dedupe_key
        if key in seen:
            continue
        seen.add(key)
        cand.order = len(out)
        out.append(cand)
    return out


# ---------------------------------------------------------------------------
# LLM: provedores suportados e transporte
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class _LLMProvider:
    name: str
    api_key_env: str
    model_env: str
    default_model: str
    endpoint: str


# Somente provedores realmente implementados aqui. `_any_llm_configured()` não
# pode responder True para uma chave que o código não sabe usar — era o que
# acontecia antes (chave presente + biblioteca ausente = zero candidatos, sem
# nenhuma mensagem para o usuário).
_LLM_PROVIDERS: tuple[_LLMProvider, ...] = (
    _LLMProvider(
        name="openai",
        api_key_env="OPENAI_API_KEY",
        model_env="OPENAI_MODEL",
        default_model="gpt-4o-mini",
        endpoint="https://api.openai.com/v1/chat/completions",
    ),
    _LLMProvider(
        name="openrouter",
        api_key_env="OPEN_ROUTER_API_KEY",
        model_env="OPEN_ROUTER_MODEL",
        default_model="openai/gpt-4o-mini",
        endpoint="https://openrouter.ai/api/v1/chat/completions",
    ),
)

_UNSUPPORTED_KEY_ENVS = ("ANTHROPIC_API_KEY", "GOOGLE_API_KEY")


def _clean_env(name: str) -> Optional[str]:
    """Lê env var removendo aspas — `env_file` do Docker pode entregar
    OPENAI_API_KEY com as aspas do .env dentro do valor, o que gera 401."""
    value = os.environ.get(name)
    if value is None:
        return None
    value = value.strip().strip('"').strip("'").strip()
    return value or None


def _configured_providers() -> list[_LLMProvider]:
    return [p for p in _LLM_PROVIDERS if _clean_env(p.api_key_env)]


def _any_llm_configured() -> bool:
    if _configured_providers():
        return True
    for env_name in _UNSUPPORTED_KEY_ENVS:
        if _clean_env(env_name):
            logger.warning(
                "[resolver] %s está configurada mas este build só suporta OpenAI / "
                "OpenRouter. Defina OPENAI_API_KEY para habilitar o Mini Agent.",
                env_name,
            )
    return False


def _extract_openai_content(data: dict[str, Any]) -> Optional[str]:
    try:
        choices = data.get("choices") or []
        if not choices:
            return None
        message = choices[0].get("message") or {}
        content = message.get("content")
        if isinstance(content, list):  # alguns provedores devolvem blocos
            content = "".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
        return content or None
    except Exception:  # pragma: no cover - defensivo
        return None


def _call_llm_provider(provider: _LLMProvider, prompt: str) -> tuple[Optional[str], Optional[str]]:
    """Chama um provedor OpenAI-compatível. Retorna (texto, erro).

    Usa o SDK `openai` se estiver instalado e, caso contrário, faz a chamada HTTP
    direto com httpx (que é dependência obrigatória do projeto). Antes, a ausência
    do pacote `openai` — que nunca esteve no requirements.txt — desligava o Mini
    Agent por completo sem nenhum aviso.
    """
    api_key = _clean_env(provider.api_key_env)
    if not api_key:
        return None, f"{provider.name}: chave ausente"
    model = _clean_env(provider.model_env) or provider.default_model

    if provider.name == "openai":
        try:
            import openai  # type: ignore

            client = openai.OpenAI(api_key=api_key, timeout=LLM_TIMEOUT_S)
            resp = client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_object"},
                temperature=0.2,
            )
            content = resp.choices[0].message.content or ""
            if content:
                record_llm_usage(provider.name, model, *usage_from_payload(getattr(resp, "usage", None)))
                return content, None
        except ImportError:
            logger.info(
                "[resolver] pacote 'openai' não instalado; usando chamada HTTP direta via httpx."
            )
        except Exception as exc:  # pragma: no cover - rede/credencial
            logger.warning("[resolver] SDK openai falhou (%s); tentando httpx direto.", exc)

    if httpx is None:
        return None, f"{provider.name}: httpx indisponível para a chamada HTTP."

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if provider.name == "openrouter":
        headers["HTTP-Referer"] = "https://github.com/synclab"
        headers["X-Title"] = "SyncLab Mini Agent"
    payload: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
    }
    try:
        with httpx.Client(timeout=LLM_TIMEOUT_S) as client:
            resp = client.post(provider.endpoint, headers=headers, json=payload)
            if resp.status_code == 400:
                # Alguns modelos não aceitam response_format — tenta sem.
                payload.pop("response_format", None)
                resp = client.post(provider.endpoint, headers=headers, json=payload)
            if not (200 <= resp.status_code < 300):
                detail = (resp.text or "")[:300]
                return None, f"{provider.name} HTTP {resp.status_code}: {detail}"
            data = resp.json()
            content = _extract_openai_content(data)
            if not content:
                return None, f"{provider.name}: resposta sem conteúdo."
            record_llm_usage(provider.name, model, *usage_from_payload(data.get("usage")))
            return content, None
    except Exception as exc:
        return None, f"{provider.name} exception: {exc}"


def _llm_complete(prompt: str) -> tuple[Optional[str], Optional[str]]:
    """Tenta cada provedor configurado, na ordem. Retorna (texto, erro)."""
    providers = _configured_providers()
    if not providers:
        return None, "Nenhum provedor LLM suportado configurado (defina OPENAI_API_KEY)."
    errors: list[str] = []
    for provider in providers:
        content, err = _call_llm_provider(provider, prompt)
        if content:
            return content, None
        if err:
            errors.append(err)
            logger.warning("[resolver] provedor %s falhou: %s", provider.name, err)
    return None, " | ".join(errors) or "LLM não retornou texto."


# ---------------------------------------------------------------------------
# LLM: parsing dos candidatos
# ---------------------------------------------------------------------------
def _parse_llm_payload(llm_raw: str) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    stripped = (llm_raw or "").strip()
    if not stripped:
        return None, "LLM não retornou texto."
    cleaned = stripped
    if "```" in stripped:
        m = re.search(r"```(?:json)?\s*([\s\S]*?)```", stripped, re.IGNORECASE)
        cleaned = m.group(1).strip() if m else stripped.replace("```json", "").replace("```", "").strip()
    try:
        return json.loads(cleaned), None
    except Exception:
        pass
    # Fallback: extrai só o array candidates de um JSON parcial/inválido.
    try:
        cand_match = re.search(r'"candidates"\s*:\s*(\[[\s\S]*\])', cleaned)
        if cand_match:
            raw_array = cand_match.group(1)
            # Corta no último ']' balanceado para tolerar truncamento.
            for end in range(len(raw_array), 0, -1):
                if raw_array[end - 1] != "]":
                    continue
                try:
                    return {"candidates": json.loads(raw_array[:end])}, None
                except Exception:
                    continue
    except Exception as exc:  # pragma: no cover - defensivo
        return None, f"JSON LLM inválido: {exc}"
    return None, "JSON LLM inválido (nenhum array 'candidates' recuperável)."


def _candidates_from_llm_payload(
    parsed: dict[str, Any], raw_input: str, *, source: str
) -> list[ToolCandidate]:
    candidates: list[ToolCandidate] = []
    raw_cands = parsed.get("candidates") or []
    if isinstance(raw_cands, dict):
        raw_cands = [raw_cands]
    for i, raw in enumerate(list(raw_cands)[:MAX_LLM_CANDIDATES]):
        if not isinstance(raw, dict):
            continue
        try:
            method_raw = raw.get("install_method")
            if not isinstance(method_raw, str):
                continue
            try:
                method = InstallMethod(method_raw.strip().lower())
            except ValueError:
                method = InstallMethod.CHOCOLATEY
            ev_raw = raw.get("env_vars") or []
            ev_list: list[PlaybookEnvVarCreate] = []
            if isinstance(ev_raw, list):
                for ev in ev_raw:
                    if not isinstance(ev, dict) or "name" not in ev or "value" not in ev:
                        continue
                    try:
                        ev_list.append(
                            PlaybookEnvVarCreate(
                                name=str(ev["name"]),
                                value=str(ev["value"]),
                                scope=ev.get("scope", "Machine"),
                                add_to_path=bool(ev.get("add_to_path", False)),
                            )
                        )
                    except Exception:
                        continue
            cand = ToolCandidate(
                order=raw.get("order", i) if isinstance(raw.get("order", i), int) else i,
                install_method=method,
                display_name=str(raw.get("display_name") or raw_input),
                version=str(raw.get("version") or ""),
                package_name=(str(raw["package_name"]) if raw.get("package_name") else None),
                download_url=(str(raw["download_url"]) if raw.get("download_url") else None),
                install_path=(str(raw["install_path"]) if raw.get("install_path") else None),
                binary_path=(str(raw["binary_path"]) if raw.get("binary_path") else None),
                env_vars=ev_list,
                install_args=(str(raw["install_args"]) if raw.get("install_args") else None),
                source=source,
            )
            cand = _normalize_candidate(cand, raw_input)
            if not cand.required_fields_ok:
                logger.info(
                    "[resolver] descarta candidato LLM %d: sem dados mínimos "
                    "(method=%s pkg=%s url=%s)",
                    i, method.value, cand.package_name, cand.download_url,
                )
                continue
            candidates.append(cand)
        except Exception as exc:
            logger.warning("[resolver] skip candidato %d: %s", i, exc)
            continue
    return candidates


def _try_llm_generate_candidates(
    raw_input: str,
    user_hints: list[str],
    *,
    rag: Optional[RagContext] = None,
) -> tuple[Optional[list[ToolCandidate]], Optional[str], Optional[str]]:
    """Returns (candidates, llm_raw, error). Sempre retorna mesmo que LLM falhe.

    `rag` são os resultados da busca em tempo real, injetados no prompt. Reduz
    drasticamente a taxa de erro em package_name/URL.
    """
    if not _any_llm_configured():
        return None, None, "Nenhum provedor LLM configurado."

    rag_ctx: RagContext = rag if rag is not None else RagContext()
    prompt = _LLM_PROMPT_TEMPLATE.format(
        raw_input=raw_input,
        user_hints=json.dumps(user_hints, ensure_ascii=False),
        rag_section=rag_ctx.to_prompt_section(),
    )
    llm_raw, error = _llm_complete(prompt)
    if not llm_raw:
        return None, None, error or "LLM não retornou texto."

    parsed, parse_err = _parse_llm_payload(llm_raw)
    if parsed is None:
        logger.warning("[resolver] %s raw_preview=%.160s", parse_err, llm_raw)
        return None, llm_raw, parse_err
    candidates = _candidates_from_llm_payload(parsed, raw_input, source="llm_rag")
    if not candidates:
        return None, llm_raw, "LLM não produziu nenhum candidato utilizável."
    return candidates, llm_raw, None


def _try_llm_repair_candidates(
    raw_input: str,
    failed: list[ToolCandidate],
    *,
    rag: Optional[RagContext] = None,
) -> tuple[list[ToolCandidate], Optional[str]]:
    """Segunda rodada: devolve ao LLM os motivos exatos de falha do sandbox.

    É o que transforma o agente em um agente de fato — antes ele tinha uma única
    chance e, se errasse, a ferramenta ficava desabilitada.
    """
    if not _any_llm_configured() or not failed:
        return [], None
    rag_ctx: RagContext = rag if rag is not None else RagContext()
    failure_lines: list[str] = []
    for cand in failed:
        alvo = (
            f"package_name='{cand.package_name}'"
            if cand.install_method == InstallMethod.CHOCOLATEY
            else f"download_url='{cand.download_url}'"
        )
        failure_lines.append(
            f"- [{cand.install_method.value}] {alvo} → REPROVADO: "
            f"{cand.failure_reason or 'motivo não registrado'}"
        )
    prompt = _LLM_REPAIR_PROMPT_TEMPLATE.format(
        raw_input=raw_input,
        failures="\n".join(failure_lines[:10]),
        rag_section=rag_ctx.to_prompt_section(),
    )
    llm_raw, error = _llm_complete(prompt)
    if not llm_raw:
        return [], error
    parsed, parse_err = _parse_llm_payload(llm_raw)
    if parsed is None:
        return [], parse_err
    return _candidates_from_llm_payload(parsed, raw_input, source="llm_repair"), None


# ---------------------------------------------------------------------------
# Candidatos determinísticos a partir do RAG (sem depender do LLM)
# ---------------------------------------------------------------------------
def _candidates_from_rag(raw_input: str, rag: RagContext) -> list[ToolCandidate]:
    """Constrói candidatos direto dos resultados de busca.

    Esta é a rede de segurança do pipeline: mesmo sem LLM (chave ausente, cota
    estourada, JSON inválido) o agente ainda consegue configurar uma ferramenta
    nova, porque os package_id vieram do repositório real do Chocolatey e os
    URLs vieram de uma busca real.
    """
    out: list[ToolCandidate] = []
    for hit in rag.choco_hits[:4]:
        if not hit.package_id:
            continue
        if not hit.is_strong_match:
            # O pacote só cita a ferramenta na descrição (ou veio do ranking do
            # site sem casar com nada). Instalar isso automaticamente colocaria
            # o software ERRADO na máquina — ex: buscar "houdini fx" e receber
            # "quixelbridge". Fica só como contexto para o LLM decidir.
            logger.info(
                "[rag] package '%s' descartado como candidato automático "
                "(match fraco: %s)", hit.package_id, hit.matched_on or "ranking do site",
            )
            continue
        display = hit.title or hit.package_id
        out.append(
            ToolCandidate(
                order=len(out),
                install_method=InstallMethod.CHOCOLATEY,
                display_name=display[:128],
                version=hit.version or "",
                package_name=hit.package_id,
                binary_path=_choco_shim_path(hit.package_id),
                binary_path_is_guess=True,
                existence_pre_verified=True,
                source="choco_repo_scrape",
            )
        )
    for hit in rag.web_hits:
        method = _method_from_url(hit.url)
        if method is None:
            continue
        install_path = _default_install_path(raw_input)
        filename = _url_filename(hit.url)
        stem = re.sub(r"\.(zip|msi|exe)$", "", filename, flags=re.IGNORECASE)
        stem = re.sub(r"[^A-Za-z0-9._-]+", "", stem) or _safe_slug(raw_input)
        out.append(
            ToolCandidate(
                order=len(out),
                install_method=method,
                display_name=(hit.title or raw_input)[:128],
                version="",
                download_url=hit.url,
                install_path=install_path,
                binary_path=f"{install_path}\\{stem}.exe",
                binary_path_is_guess=True,
                unrelated_to_request=not _looks_related(raw_input, hit.url, hit.title),
                source="web_scrape_ddg",
            )
        )
    return out


# ---------------------------------------------------------------------------
# Sandbox de validação
# ---------------------------------------------------------------------------
def _filename_from_headers(final_url: str, headers: dict[str, Any]) -> str:
    """Nome do arquivo real: Content-Disposition tem prioridade sobre o URL.

    Muitos downloads oficiais (VS Code, SourceForge, Adoptium) redirecionam para
    um URL sem extensão e informam o nome só no header — antes esses candidatos
    eram reprovados por engano.
    """
    cd = ""
    for key in ("content-disposition", "Content-Disposition"):
        if headers.get(key):
            cd = str(headers[key])
            break
    if cd:
        m = re.search(r"filename\*\s*=\s*UTF-8''([^;]+)", cd, re.IGNORECASE)
        if not m:
            m = re.search(r'filename\s*=\s*"?([^";]+)"?', cd, re.IGNORECASE)
        if m:
            return unquote(m.group(1)).strip().lower()
    return urlparse(final_url or "").path.lower()


def _header_value(headers: dict[str, Any], name: str) -> str:
    for key in (name, name.title(), name.upper()):
        value = headers.get(key)
        if value:
            return str(value)
    return ""


def _content_length_from_headers(status: int, headers: dict[str, Any]) -> Optional[int]:
    """Tamanho real do arquivo.

    Em respostas 206 (usamos Range de 8KB como fallback) o Content-Length vale
    8193 — o total verdadeiro só aparece em Content-Range. Sem este tratamento
    o fallback GET-Range reprovava TODO arquivo válido por "muito pequeno".
    """
    if status == 206:
        cr = _header_value(headers, "content-range")
        m = re.search(r"/\s*(\d+)\s*$", cr)
        if m:
            try:
                return int(m.group(1))
            except ValueError:
                pass
        return None
    raw = _header_value(headers, "content-length")
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _validate_headers_for_ext(
    final_url: str, method: InstallMethod, status: int, headers: dict[str, Any]
) -> tuple[bool, Optional[int], Optional[str]]:
    if not (200 <= status < 300):
        return False, status, f"HTTP {status}"

    content_type = _header_value(headers, "content-type").lower()
    filename = _filename_from_headers(final_url, headers)
    cl_int = _content_length_from_headers(status, headers)

    ext_ok = filename.endswith(f".{method.value}")
    binary_ct = any(ct in content_type for ct in _BINARY_CONTENT_TYPES)

    if not ext_ok:
        if "text/html" in content_type or "text/plain" in content_type:
            return False, cl_int, (
                f"O servidor devolveu uma página ({content_type or 'text/html'}) e não um "
                f"arquivo .{method.value}. Use o link direto do arquivo."
            )
        if not binary_ct:
            return False, cl_int, (
                f"URL após redirect não aponta para um arquivo .{method.value} "
                f"(nome='{filename or 'n/d'}', content-type='{content_type or 'n/d'}')."
            )
        # Extensão desconhecida mas content-type binário: aceitamos.

    if cl_int is not None and cl_int < SANDBOX_MIN_CONTENT_LENGTH:
        return False, cl_int, (
            f"Content-Length muito pequeno ({cl_int} bytes): suspeita de página de erro."
        )
    return True, cl_int, None


def _http_client_headers(*, extra: Optional[dict[str, str]] = None) -> dict[str, str]:
    hdrs: dict[str, str] = {
        "User-Agent": HTTP_USER_AGENT,
        "Accept": "*/*",
        "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
    }
    if extra:
        hdrs.update(extra)
    return hdrs


def _choco_feed_has_entries(status_code: int, text: str) -> bool:
    """O Chocolatey Community API retorna HTTP 200 mesmo para package_id inexistente
    (apenas um feed vazio <feed> sem nenhum <entry>). Temos que checar o conteúdo
    do XML para realmente saber se o pacote EXISTE."""
    if not (200 <= status_code < 300):
        return False
    if not text:
        return False
    return "<entry" in text.lower() or "id>pkg:" in text.lower()


def choco_package_exists(
    package_id: str, *, timeout_s: int = HTTP_TIMEOUT_S, attempts: int = 3
) -> tuple[bool, Optional[str], bool]:
    """Consulta o feed OData oficial. Retorna (existe, motivo_da_falha).

    Faz novas tentativas em erro de rede: o feed do Chocolatey é lento e um
    timeout esporádico reprovava o candidato CERTO, deixando o pipeline aceitar
    um candidato pior logo abaixo na fila (ex: 'kubernetes-cli' dava timeout e
    'kyverno-cli' ganhava a vaga).
    """
    choco_id = (package_id or "").strip()
    if not choco_id or any(ch in choco_id for ch in (" ", "\n", "\t", "/", "\\")):
        return False, f"package_name do Chocolatey inválido: '{package_id}'.", False
    if httpx is None:
        return True, None, False  # sem rede: não bloqueia o fluxo
    api_url = f"https://community.chocolatey.org/api/v2/Packages()?$filter=Id eq '{choco_id}'"
    last_exc: Optional[str] = None
    for attempt in range(max(1, attempts)):
        try:
            with httpx.Client(
                timeout=timeout_s * (attempt + 1), follow_redirects=True
            ) as client:
                r = client.get(
                    api_url,
                    headers=_http_client_headers(
                        extra={"Accept": "application/atom+xml,application/xml;q=0.9"}
                    ),
                )
                if r.status_code in (429, 500, 502, 503, 504):
                    # Rate limit / indisponibilidade: repetir na hora só piora.
                    last_exc = f"Chocolatey API retornou HTTP {r.status_code}"
                    time.sleep(_BACKOFF_BASE_S * (2 ** attempt))
                    continue
                if not (200 <= r.status_code < 300):
                    return False, f"Chocolatey API retornou HTTP {r.status_code}.", False
                if _choco_feed_has_entries(r.status_code, r.text or ""):
                    return True, None, False
                return (
                    False,
                    (
                        f"Chocolatey package '{choco_id}' não existe no repositório oficial. "
                        f"Confira em https://community.chocolatey.org/packages?q={quote_plus(choco_id)}"
                    ),
                    False,
                )
        except Exception as exc:
            last_exc = str(exc)
            logger.info(
                "[sandbox] tentativa %d/%d falhou para package '%s': %s",
                attempt + 1, attempts, choco_id, exc,
            )
            time.sleep(_BACKOFF_BASE_S * (2 ** attempt))
    return (
        False,
        (
            f"Não foi possível confirmar o pacote '{choco_id}': o repositório Chocolatey "
            f"não respondeu após {attempts} tentativas ({last_exc}). "
            f"Tente resolver a ferramenta novamente."
        ),
        True,
    )


def _run_sandbox_for_candidate(cand: ToolCandidate) -> None:
    """Popula cand.status / failure_reason / http_* em-place."""
    if cand.blocked_reason:
        cand.status = CandidateStatus.FAILED
        cand.failure_reason = cand.blocked_reason
        return
    if not cand.required_fields_ok:
        cand.status = CandidateStatus.FAILED
        cand.failure_reason = (
            "Campos obrigatórios faltando (package_name/download_url/install_path/binary_path)."
        )
        return

    if cand.install_method == InstallMethod.CHOCOLATEY:
        exists, reason, transient = choco_package_exists(cand.package_name or "")
        if exists:
            cand.status = CandidateStatus.PASSED
            cand.transient_failure = False
            cand.failure_reason = None  # limpa a falha da tentativa anterior
            return
        if transient and cand.existence_pre_verified:
            # O feed OData está fora do ar, mas este package_id foi lido da
            # listagem do próprio repositório: a existência já está comprovada.
            logger.info(
                "[sandbox] feed OData indisponível; aceitando '%s' pela listagem "
                "do repositório.", cand.package_name,
            )
            cand.status = CandidateStatus.PASSED
            return
        cand.status = CandidateStatus.FAILED
        cand.failure_reason = reason
        cand.transient_failure = transient
        return

    # ZIP / MSI / EXE -> HEAD URL
    url = cand.download_url or ""
    if not url.startswith(("http://", "https://")):
        cand.status = CandidateStatus.FAILED
        cand.failure_reason = f"download_url inválido (não começa com http(s)://): {url!r}"
        return
    if httpx is None:
        cand.status = CandidateStatus.PASSED
        return

    # Estratégia: (1) HEAD → se falhar, (2) GET parcial Range 8KB → (3) GET.
    # Muitos CDNs retornam 403/405 no HEAD (Python.org, SourceForge, etc).
    last_error: Optional[str] = None
    last_status: Optional[int] = None
    last_cl: Optional[int] = None
    try:
        with httpx.Client(timeout=HTTP_TIMEOUT_S, follow_redirects=True) as client:
            r = client.head(url, headers=_http_client_headers())
            last_status = r.status_code
            final_url = str(r.url) if hasattr(r, "url") else url
            ok, cl, reason = _validate_headers_for_ext(
                final_url, cand.install_method, r.status_code, dict(r.headers)
            )
            last_cl = cl
            if ok:
                cand.http_status_code = r.status_code
                cand.http_content_length = cl
                cand.status = CandidateStatus.PASSED
                return
            last_error = reason or f"HEAD falhou (HTTP {r.status_code})."
    except Exception as exc:
        last_error = f"HEAD exception: {exc}"

    # Fallback 1: GET com Range de 8KB (leve; o tamanho real vem em Content-Range)
    try:
        with httpx.Client(timeout=HTTP_TIMEOUT_S, follow_redirects=True) as client:
            rng_hdrs = _http_client_headers(extra={"Range": "bytes=0-8192"})
            with client.stream("GET", url, headers=rng_hdrs) as r:
                last_status = r.status_code
                final_url = str(r.url) if hasattr(r, "url") else url
                ok, cl, reason = _validate_headers_for_ext(
                    final_url, cand.install_method, r.status_code, dict(r.headers)
                )
                last_cl = cl
                if ok:
                    cand.http_status_code = r.status_code
                    cand.http_content_length = cl
                    cand.status = CandidateStatus.PASSED
                    return
                last_error = f"{last_error or ''} | GET-Range: {reason or 'n/d'}".strip(" |")
    except Exception as exc2:
        last_error = f"{last_error or ''} | GET-Range exception: {exc2}".strip(" |")

    # Fallback 2: GET completo (lê só o começo do corpo) — último recurso
    try:
        with httpx.Client(timeout=HTTP_TIMEOUT_S, follow_redirects=True) as client:
            with client.stream("GET", url, headers=_http_client_headers()) as r:
                last_status = r.status_code
                final_url = str(r.url) if hasattr(r, "url") else url
                try:
                    next(iter(r.iter_bytes(1024)), b"")
                except Exception:
                    pass
                ok, cl, reason = _validate_headers_for_ext(
                    final_url, cand.install_method, r.status_code, dict(r.headers)
                )
                last_cl = cl
                if ok:
                    cand.http_status_code = r.status_code
                    cand.http_content_length = cl
                    cand.status = CandidateStatus.PASSED
                    return
                last_error = f"{last_error or ''} | GET: {reason or 'n/d'}".strip(" |")
    except Exception as exc3:
        last_error = f"{last_error or ''} | GET exception: {exc3}".strip(" |")

    cand.http_status_code = last_status
    cand.http_content_length = last_cl
    cand.status = CandidateStatus.FAILED
    # Sem nenhum status HTTP o problema foi de rede, não do URL em si.
    cand.transient_failure = last_status is None
    cand.failure_reason = (
        f"Nenhuma das 3 tentativas HTTP (HEAD → GET-Range → GET) passou. "
        f"Resumo: {last_error or 'n/d'}."
    )


# ---------------------------------------------------------------------------
# Agente principal
# ---------------------------------------------------------------------------
@dataclass
class _GatherResult:
    candidates: list[ToolCandidate]
    llm_raw: Optional[str]
    rag: Optional[RagContext]
    llm_error: Optional[str] = None


class ToolResolverAgent:
    """Agente de resolução de ferramentas.

    Pipeline: known_tools (fastpath) → RAG (Chocolatey + web) → LLM sobre o RAG
    → candidatos determinísticos do RAG → sandbox → (se todos falharem) rodada de
    reparo com o LLM → salva o vencedor.
    """

    def __init__(self, repository: PlaybookToolsRepository) -> None:
        self._repo = repository

    # ------------------------------------------------------------------
    def _try_fastpath_known(
        self, raw_input: str, user_hints: list[str]
    ) -> Optional[ToolCandidate]:
        resolved = try_resolve_known_tool(raw_input, user_hints)
        if resolved is None:
            return None
        try:
            method = (
                InstallMethod(resolved.install_method.value)
                if hasattr(resolved.install_method, "value")
                else InstallMethod(str(resolved.install_method).lower())
            )
        except Exception:
            method = InstallMethod.CHOCOLATEY
        ev_creates: list[PlaybookEnvVarCreate] = []
        for ev in resolved.env_vars or []:
            try:
                ev_creates.append(
                    PlaybookEnvVarCreate(
                        name=ev.name,
                        value=ev.value,
                        scope=getattr(ev, "scope", "Machine"),
                        add_to_path=bool(getattr(ev, "add_to_path", False)),
                    )
                )
            except Exception:
                continue
        return ToolCandidate(
            order=0,
            install_method=method,
            display_name=resolved.display_name or raw_input,
            version=resolved.version or "",
            package_name=resolved.package_name,
            download_url=resolved.download_url,
            install_path=resolved.install_path,
            binary_path=resolved.binary_path,
            env_vars=ev_creates,
            create_shortcut=resolved.create_shortcut if resolved.create_shortcut is not None else True,
            source="known_tools",
        )

    # ------------------------------------------------------------------
    def _gather(self, raw_input: str, user_hints: list[str]) -> _GatherResult:
        out: list[ToolCandidate] = []

        # ETAPA 0 — fastpath do catálogo. Resolve sem rede e sem LLM.
        fast = self._try_fastpath_known(raw_input, user_hints)
        if fast is not None:
            return _GatherResult(candidates=self._pad(out + [fast]), llm_raw=None, rag=None)

        # ETAPA 1 — RAG: buscar fontes reais ANTES de raciocinar.
        rag_ctx: RagContext
        try:
            rag_ctx = _rag_collect_context(raw_input, user_hints)
            logger.info(
                "[rag] resultados raw=%r choco=%d web=%d erros=%d",
                raw_input[:40],
                len(rag_ctx.choco_hits),
                len(rag_ctx.web_hits),
                len(rag_ctx.errors),
            )
        except Exception as exc:  # pragma: no cover - RAG nunca deve quebrar flow
            logger.warning("[rag] coleta falhou (não quebra, segue sem RAG): %s", exc)
            rag_ctx = RagContext()

        # ETAPA 2 — LLM raciocinando SOBRE o resultado da busca.
        llm_raw: Optional[str] = None
        llm_error: Optional[str] = None
        try:
            llm_cands, llm_raw, llm_error = _try_llm_generate_candidates(
                raw_input, user_hints, rag=rag_ctx,
            )
            if llm_cands:
                out.extend(llm_cands)
            elif llm_error:
                logger.warning("[resolver] LLM sem candidatos para %r: %s", raw_input, llm_error)
        except Exception as exc:
            llm_error = str(exc)
            logger.warning("[resolver] LLM gather falhou: %s", exc)

        # ETAPA 3 — candidatos determinísticos do RAG (rede de segurança).
        out.extend(_candidates_from_rag(raw_input, rag_ctx))

        # Guarda contra instalar o software ERRADO: um package_name que não
        # lembra o pedido do usuário só é aceito se a busca tiver casado por id
        # ou título (evidência forte). Caso contrário é bloqueado antes de
        # qualquer requisição — ex: pedir "houdini fx" e receber "quixelbridge",
        # que aparece na busca só porque cita Houdini na descrição.
        _block_mismatched_candidates(out, raw_input, rag_ctx)

        # Candidatos que não lembram o pedido do usuário vão para o fim da fila:
        # só são tentados se todos os plausíveis falharem.
        out.sort(key=lambda c: 1 if c.unrelated_to_request else 0)
        candidates = _dedupe_candidates(out)
        return _GatherResult(
            candidates=self._pad(candidates, raw_input=raw_input),
            llm_raw=llm_raw,
            rag=rag_ctx,
            llm_error=llm_error,
        )

    # ------------------------------------------------------------------
    def _pad(self, candidates: list[ToolCandidate], *, raw_input: str = "") -> list[ToolCandidate]:
        """Garante o mínimo de candidatos exigido pela especificação."""
        out = list(candidates)
        # Nunca replica um candidato já bloqueado: encheria o relatório de
        # falhas idênticas sem acrescentar nenhuma chance real de sucesso.
        usable = [c for c in out if not c.blocked_reason]
        if not usable and out:
            # Todos bloqueados: um palpite pelo nome é a única chance restante,
            # e uma única vez — repetir o mesmo palpite não resolve nada.
            guess = _safe_slug(raw_input, fallback="tool")
            if guess not in {(c.package_name or "").lower() for c in out}:
                out.append(
                    ToolCandidate(
                        order=len(out),
                        install_method=InstallMethod.CHOCOLATEY,
                        display_name=raw_input or guess,
                        version="",
                        package_name=guess,
                        binary_path=_choco_shim_path(guess),
                        binary_path_is_guess=True,
                        source="name_guess",
                    )
                )
            return out
        while len(out) < MIN_CANDIDATES:
            if usable:
                template = usable[0]
                out.append(
                    ToolCandidate(
                        order=len(out),
                        install_method=template.install_method,
                        display_name=template.display_name,
                        version=template.version,
                        package_name=template.package_name,
                        download_url=template.download_url,
                        install_path=template.install_path,
                        binary_path=template.binary_path,
                        env_vars=list(template.env_vars),
                        install_args=template.install_args,
                        binary_path_is_guess=template.binary_path_is_guess,
                        create_shortcut=template.create_shortcut,
                        unrelated_to_request=template.unrelated_to_request,
                        blocked_reason=template.blocked_reason,
                        existence_pre_verified=template.existence_pre_verified,
                        source=f"{template.source}-fallback",
                    )
                )
            else:
                # Último recurso: o nome do usuário como package_id do Chocolatey.
                # O sandbox confirma (ou não) contra o repositório oficial.
                guess = _safe_slug(raw_input, fallback="tool")
                out.append(
                    ToolCandidate(
                        order=len(out),
                        install_method=InstallMethod.CHOCOLATEY,
                        display_name=raw_input or guess,
                        version="",
                        package_name=guess,
                        binary_path=_choco_shim_path(guess),
                        binary_path_is_guess=True,
                        source="name_guess",
                    )
                )
        return out

    # ------------------------------------------------------------------
    def _gather_initial_candidates(
        self, raw_input: str, user_hints: list[str]
    ) -> tuple[list[ToolCandidate], Optional[str]]:
        """Compat: mantém a assinatura usada pelos testes existentes."""
        result = self._gather(raw_input, user_hints)
        return result.candidates, result.llm_raw

    # ------------------------------------------------------------------
    @staticmethod
    def _run_sandbox_round(
        candidates: list[ToolCandidate],
    ) -> tuple[Optional[ToolCandidate], Optional[int], int]:
        tries = 0
        for idx, cand in enumerate(candidates):
            tries += 1
            _run_sandbox_for_candidate(cand)
            if cand.status != CandidateStatus.PASSED:
                continue
            # Antes de aceitar, reavalia os candidatos de MAIOR prioridade que
            # caíram só por falha de rede. Sem isso, um timeout no candidato
            # certo entregava a vaga para o candidato seguinte, que pode ser
            # outro software (ex: 'kubernetes-cli' → 'kyverno-cli').
            for prev_idx, prev in enumerate(candidates[:idx]):
                if not prev.transient_failure:
                    continue
                logger.info(
                    "[sandbox] reavaliando candidato %d (%s) que falhou por rede "
                    "antes de aceitar o candidato %d.",
                    prev_idx, prev.package_name or prev.download_url, idx,
                )
                tries += 1
                _run_sandbox_for_candidate(prev)
                if prev.status == CandidateStatus.PASSED:
                    return prev, prev_idx, tries
            return cand, idx, tries
        return None, None, tries

    # ------------------------------------------------------------------
    def resolve_and_save(
        self,
        tool_id: str,
        user_id: int,
        raw_input: str,
        user_hints: Optional[list[str]] = None,
    ) -> ToolResolveResult:
        user_hints = user_hints or []
        gathered = self._gather(raw_input, user_hints)
        candidates = gathered.candidates

        winner, winner_order, tries = self._run_sandbox_round(candidates)

        # Rodada de reparo: devolve ao LLM o motivo exato de cada reprovação.
        if winner is None and gathered.rag is not None:
            try:
                repaired, repair_err = _try_llm_repair_candidates(
                    raw_input, candidates, rag=gathered.rag
                )
                if repair_err:
                    logger.warning("[resolver] rodada de reparo falhou: %s", repair_err)
                if repaired:
                    _block_mismatched_candidates(repaired, raw_input, gathered.rag)
                    already = {c.dedupe_key for c in candidates}
                    fresh = [c for c in repaired if c.dedupe_key not in already]
                    if fresh:
                        logger.info(
                            "[resolver] rodada de reparo trouxe %d candidatos novos para %r",
                            len(fresh), raw_input,
                        )
                        candidates = candidates + fresh
                        winner, w_idx, extra_tries = self._run_sandbox_round(fresh)
                        tries += extra_tries
                        if winner is not None and w_idx is not None:
                            winner_order = candidates.index(winner)
            except Exception as exc:  # pragma: no cover - reparo nunca quebra o fluxo
                logger.warning("[resolver] exceção na rodada de reparo: %s", exc)

        final_error: Optional[str] = None
        if winner is not None:
            update_payload = _candidate_to_update(winner)
            try:
                self._repo.update_tool(user_id, tool_id, update_payload)
                self._repo.mark_resolving(user_id, tool_id, flag=False)
            except Exception as exc:
                logger.error("[resolver] erro ao salvar vencedor: %s", exc)
                final_error = f"Erro ao salvar no banco: {exc}"
                winner = None
                winner_order = None
        if winner is None:
            final_error = final_error or self._build_failure_message(
                raw_input, candidates, gathered
            )
            description_raw = (
                f"Não foi possível resolver automaticamente. {final_error} "
                "Edite a ferramenta manualmente para configurar."
            )
            description = _truncate_description(description_raw)
            try:
                self._repo.update_tool(
                    user_id,
                    tool_id,
                    PlaybookToolUpdate(enabled=False, description=description),
                )
            except Exception as exc:
                logger.error("[resolver] erro ao atualizar description de falha: %s", exc)
                final_error = f"{final_error} | {exc}"
            finally:
                # Garante que resolving SEMPRE fecha, mesmo se description falhar.
                try:
                    self._repo.mark_resolving(user_id, tool_id, flag=False)
                except Exception as exc2:
                    logger.error("[resolver] erro ao fechar resolving flag: %s", exc2)

        return ToolResolveResult(
            resolved=winner is not None,
            winner_order=winner_order,
            winner=winner,
            all_candidates=candidates,
            tries=tries,
            final_error=final_error,
            llm_raw_response=gathered.llm_raw,
            rag_context=gathered.rag,
        )

    # ------------------------------------------------------------------
    @staticmethod
    def _build_failure_message(
        raw_input: str, candidates: list[ToolCandidate], gathered: _GatherResult
    ) -> str:
        """Mensagem acionável: diz ao usuário O QUE fazer, não só que falhou."""
        if not _any_llm_configured():
            return (
                "O Mini Agent está sem provedor LLM configurado (defina OPENAI_API_KEY "
                "no .env e reinicie o backend). Sem ele só o catálogo interno de "
                "ferramentas é resolvido automaticamente."
            )
        if gathered.rag is not None and gathered.rag.is_empty:
            return (
                f"A busca em tempo real não encontrou nenhum pacote Chocolatey nem "
                f"arquivo de instalação para '{raw_input}'. Tente um nome mais "
                f"específico (ex: 'postgresql' em vez de 'banco de dados') ou "
                f"cadastre a ferramenta manualmente."
            )
        seen: set[str] = set()
        reasons: list[str] = []
        for cand in candidates:
            reason = f"[{cand.install_method.value}] {cand.failure_reason or 'n/a'}"
            if reason in seen:
                continue
            seen.add(reason)
            reasons.append(reason)
        return (
            f"Nenhum dos {len(candidates)} candidatos passou no sandbox. "
            f"Causas: {'; '.join(reasons[:4])}"
        )


# ---------------------------------------------------------------------------
# Dependência FastAPI
# ---------------------------------------------------------------------------
def get_tool_resolver_agent() -> ToolResolverAgent:
    """Dependência FastAPI: Depends(get_tool_resolver_agent)."""
    from app.playbook_tools.repository import get_playbook_repo

    repo = get_playbook_repo()
    return ToolResolverAgent(repository=repo)
