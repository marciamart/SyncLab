# Implementação — ToolResolverAgent (Mini Agent) + SyncService adaptado

Este documento detalha como devem ser implementados os dois componentes centrais:

1. **`ToolResolverAgent`** (LLM Mini Agent) — recebe o nome bruto ("Python 3.11"), consulta a LLM, gera até 5 candidatos, testa no sandbox, elege o vencedor e salva no SQLite.
2. **Alterações no `SyncService`** — antes de chamar o AnsibleRunner, carrega as ferramentas `enabled=1` do usuário, invoca o `DynamicPlaybookGenerator` e executa o YAML dinâmico recém-gerado.

---

# 1. ToolResolverAgent (app/playbook_tools/resolver_agent.py)

## 1.1 Dependências

- **LLM**: usar integração via `get_llm_config` com provedor padrão OpenAI; fallback para Anthropic e Gemini.
- **HTTP Client**: `httpx` (async) ou `requests` (sync em thread background) para HEAD/GET nas URLs.
- **Web search (RAG — OBRIGATÓRIO, p/ dados reais)** : 2 fontes implementadas, sem depender de nenhuma API paga:
  1. **Chocolatey Community (scrape HTML)**: `GET https://community.chocolatey.org/packages?q=<QUERY>&sortOrder=relevance`. Parsing dos cards `<li class="package-listing" data-package-id="…" data-package-version="…">`. Extrai `.package-listing-title`, `.package-listing-description`. Top 10 hits ordenados por match (starts-with query, contains query, else).
  2. **DuckDuckGo (scrape HTML mirror)**: `GET https://html.duckduckgo.com/html/?q=<QUERY+windows+download+x64+.exe+.msi+.zip+portable>&s=0`. Parsing por `<a class="result__a" href="https://links.duckduckgo.com/d.js?…uddg=<URL_ENCODED>…">` e `<a class="result__url" href="/l/?uddg=<URL_ENCODED>">`. Resolve URL alvo decodificando o query param `uddg` com `urllib.parse.unquote`. Top 5 URLs.

## 1.2 Contrato / Tipos internos

```python
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional
from app.playbook_tools.schemas import InstallMethod, PlaybookEnvVarCreate

class CandidateStatus(str, Enum):
    PENDING = "pending"
    PASSED = "passed"
    FAILED = "failed"

@dataclass
class ToolCandidate:
    """Um candidato de instalação para a ferramenta alvo. Ordem 0 = maior prioridade."""
    order: int
    install_method: InstallMethod
    display_name: str
    version: str
    package_name: Optional[str] = None            # para chocolatey
    download_url: Optional[str] = None             # para zip/msi/exe
    install_path: Optional[str] = None
    binary_path: Optional[str] = None
    env_vars: list[PlaybookEnvVarCreate] = field(default_factory=list)
    install_args: Optional[str] = None             # argumentos extras (MSI/EXE)
    source: str = "llm"                            # de onde veio o candidato: "known_tools", "llm_rag", "choco_repo_scrape", "web_scrape_ddg", "heuristic_dummy"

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


@dataclass
class ToolResolveInput:
    raw_input: str                               # "Python 3.11"
    user_hints: list[str]                        # ["prefere_chocolatey"]
    user_id: int
    tool_id: str                                 # UUID já criado na row `resolving=1`

@dataclass
class ToolResolveResult:
    """Saída final do agente, para ser persistida no Repository."""
    resolved: bool
    winner_order: Optional[int]
    winner: Optional[ToolCandidate]
    all_candidates: list[ToolCandidate]
    tries: int
    final_error: Optional[str]
    llm_raw_response: Optional[str] = None        # só para auditoria se precisar
    rag_context_snapshot: Optional[dict[str, Any]] = None  # {"choco_hits": n, "web_hits": n, "errors": [...]} p/ diagnóstico
```

## 1.3 Camada RAG (tipos + pipeline)

O agente tem 4 dataclasses dedicadas ao RAG, definidas acima do pipeline de geração de candidatos:

```python
from dataclasses import dataclass, field

@dataclass
class ChocoPackageSearchHit:
    """1 package encontrado no Chocolatey Community via scrape HTML."""
    package_id: str
    version: str
    title: str
    summary: str = ""

    def format_prompt_line(self, rank: int) -> str:
        """Monta 1 linha do prompt LLM. Ex.:
        [1] Package id='altium-designer' version='24.2.1' title='Altium Designer 24' summary='PCB design professional'
        """
        ...

@dataclass
class WebSearchHit:
    """1 URL / link encontrado no DuckDuckGo HTML scrape."""
    url: str
    title: str = ""
    snippet: str = ""

    def format_prompt_line(self, rank: int) -> str:
        ...

@dataclass
class RagContext:
    """Container agregado (NÃO é Optional). Nunca é None; erros ficam em `.errors`."""
    choco_hits: list[ChocoPackageSearchHit] = field(default_factory=list)
    web_hits: list[WebSearchHit] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_prompt_section(self) -> str:
        """Monta o bloco de texto que é interpolado como {rag_section} no prompt LLM.

        Inclui cabeçalhos:
          ── RESULTADOS DA PESQUISA EM TEMPO REAL (RAG) ──
          ── PACOTES CHOCOLATEY ENCONTRADOS ──
          ── DOWNLOADS DIRETOS ENCONTRADOS NA WEB ──
        E as regras estritas no final:
          "Package_name SÓ pode ser UM DOS package_id ABAIXO. NÃO invente!"
          "download_url SÓ pode ser UM DOS URLs acima. Não invente!"
        """
        ...

# Funções de busca (top-level, pure)
def _rag_search_chocolatey(query: str, *, top: int = 10, timeout_s: int = 12) -> tuple[list[ChocoPackageSearchHit], Optional[str]]:
    """Fonte #1 — scrape HTML página de busca chocolatey.org/packages?q=..."""
    ...

def _rag_search_duckduckgo(query: str, *, top: int = 5, timeout_s: int = 12) -> tuple[list[WebSearchHit], Optional[str]]:
    """Fonte #2 — scrape HTML mirror html.duckduckgo.com/html/?q=QUERY+enhanced"""
    ...

def _rag_collect_context(raw_input: str, user_hints: list[str]) -> RagContext:
    """Aggregator safe (SEM exceptions). Retorna SEMPRE um RagContext válido.

    Erros de rede / httpx ausente → append em `.errors`. NÃO levanta.
    Custo total esperado: ~800 ms → 2,5 s (2 buscas HTTPS em paralelo não).
    """
    ...
```

### 1.3.1 Ordem estrita do pipeline no `_gather_initial_candidates`

```
Entrada: raw_input = "Houdini FX 19", user_hints = []

ETAPA 0. Fastpath known_tools (37 hardcoded)
         se acertar → retorna 1 candidato. RAG + LLM NÃO executam.
         se len(fastpath_candidates) == 0 → segue para ETAPA 1.

ETAPA 1. RAG (busca em tempo real)
         ctx = _rag_collect_context(raw_input, user_hints)
         → log: logger.info("[rag] raw=%r choco=%d web=%d erros=%d", ...)

ETAPA 2. LLM + prompt
         candidates, llm_raw, parsed = _try_llm_generate_candidates(
             raw_input, user_hints,
             rag=ctx,                         # ← ctx é passado aqui, NUNCA None
         )

ETAPA 3. Se len(candidates) < MIN → complementa com heurística / dummy fallback.

Saída: lista ordenada de 5 ToolCandidate
```

## 1.4 Interface pública

```python
from abc import ABC, abstractmethod

class ToolResolverAgent(ABC):
    @abstractmethod
    def resolve_and_save(
        self,
        tool_id: str,
        user_id: int,
        raw_input: str,
        user_hints: Optional[list[str]] = None,
    ) -> ToolResolveResult:
        """
        Bloco principal executado em thread background.
        1) Parse do input.
        2) Chamada LLM para gerar 5 candidatos ordenados.
        3) Loop: para candidato 0..4: validar campos obrigatórios + rodar sandbox.
        4) Encontrou vencedor? mark_resolving(tool_id, False) + atualiza a row do SQLite com todos os campos do candidato.
        5) Todos falharam? mark_resolving(tool_id, False) + enabled=0 + description explicativa.
        """
        raise NotImplementedError
```

## 1.5 Passo a passo do `resolve_and_save`

```
Entrada:  raw_input = "Python 3.11"
Passo 0   Fastpath known_tools (catálogo de 37 ferramentas hardcoded: Git, Python, Node, VSC,
          Java 19, Ruby 3, Blender, Netbeans, Postman, DBeaver, PHP, Wireshark, Eclipse CPP/Java,
          Code::Blocks, JetBrains Toolbox, Godot, Unity Hub, MySQL Workbench, SQLiteBrowser,
          FileZilla, LibreOffice, OBS, Audacity, GIMP, Inkscape, VirtualBox, Vagrant, etc.) →
          se houver match parcial exato, retorna ToolCandidate(source="known_tools").
          PULA toda a sequência abaixo (RAG + LLM + sandbox + persistência extra).
          Tempo esperado < 200ms.

Passo 1   RAG — RETRIEVAL (busca de internet, SÓ se o fastpath falhou)
          ctx = _rag_collect_context(raw_input, user_hints)
          -> Fonte #1 Choco: GET https://community.chocolatey.org/packages?q=python+3.11&sortOrder=relevance
             HTML parse → top 10 packages (package_id/version/title/summary)
          -> Fonte #2 DDG: GET https://html.duckduckgo.com/html/?q=python+3.11+windows+download+x64+.exe+.msi+.zip+portable
             HTML parse → top 5 URLs reais (decode uddg= param de redirect DDG)
          -> Se alguma fonte falhar (timeout / 429 / rede caiu / parse inválido):
             append em ctx.errors; NÃO aborta. LLM prompt recebe "Nenhum encontrado" e continua.
          -> logger.info("[rag] raw=%r choco=%d web=%d erros=%d", raw, len(choco), len(web), len(errs))

Passo 2   Parse com LLM -> parsed = { ... } (mesmo que antes).
          *MAS AGORA o prompt LLM TEM {rag_section} com as 2 listas reais + regras.*

Passo 3   Gerar 5 candidatos (LLM + fallback heurísticas), COM restrições RAG:
          - package_name SÓ pode ser UM DOS choco_hits[i].package_id
          - download_url SÓ pode ser UM DOS web_hits[i].url
          - Se as listas estiverem vazias, fallback para heurística (mesma taxa dummy de antes).

Passo 4   Validar REQUIRED_FIELDS de cada candidato; se faltar, marca FAILED imediatamente sem gastar rede.

Passo 5   Sandbox test (um por vez). Idem original.

Passo 6   Eleger primeiro candidato status == PASSED. Se nenhum passou → description detalhada, enabled=0.

Passo 7   Persistir no Repository.update_tool(). Description indica a fonte real usada:
          - "Resolvido automaticamente via known_tools" se foi fastpath.
          - "Resolvido automaticamente via llm (dados RAG: choco=X hits web=Y hits)" se passou por RAG.
          - "Não foi possível resolver automaticamente. Edite manualmente." se todos os candidatos falharam.
          Atualiza: version, install_method, package_name/download_url, install_path, binary_path,
          env_vars[], resolving=0, last_resolved_at=now(), sandbox_attempts+=1.
```

## 1.6 Prompt da LLM (ATUALIZADO com {rag_section} obrigatório)

```
Você é um especialista em automação de laboratórios Windows com Ansible + Chocolatey + MSI/ZIP portable.

O usuário quer instalar um software em máquinas Windows 10/11 amd64.

INFORMAÇÕES FORNECIDAS:
- Nome bruto digitado pelo usuário: "{raw_input}"
- Dicas do usuário: {user_hints}
- Ambiente alvo: Windows 11 Pro 64-bit, OpenSSH Server, Ansible com ansible.windows, shell PowerShell, Admin elevado.
- Restrição importante: instalações QUIET / SILENCIOSAS, sem reboot obrigatório.

── RESULTADOS DA PESQUISA EM TEMPO REAL (RAG) ──
{{ rag_section }}
── FIM DA SEÇÃO RAG ──

REGRAS OBRIGATÓRIAS VINDAS DA BUSCA RAG ACIMA:
  1. Para candidatos install_method=chocolatey → O campo "package_name"
     SÓ pode ser UM DOS package_id listados no bloco "PACOTES CHOCOLATEY ENCONTRADOS".
     NÃO invente um package name. Se o bloco estiver vazio, use o melhor chute heurístico.
  2. Para candidatos install_method IN (zip / msi / exe) → O campo "download_url"
     SÓ pode ser UM DOS URLs listados no bloco "DOWNLOADS DIRETOS ENCONTRADOS NA WEB".
     NÃO invente um URL. NÃO aponte para páginas HTML (de download). Prefira URLs
     que terminam com .zip / .msi / .exe. Se o bloco estiver vazio, heurística.

SUA TAREFA: gerar EXATAMENTE 5 CANDIDATOS DE INSTALAÇÃO ORDENADOS POR PRIORIDADE.
Prioridade dos métodos (maior → menor):
  1. Chocolatey package (`install_method=chocolatey`)
  2. Instalador MSI oficial silencioso (`install_method=msi`)
  3. Arquivo ZIP portable oficial (não precisa de instalador) (`install_method=zip`)
  4. Instalador EXE oficial (`install_method=exe`)
  5. Script / executável genérico

PARA CADA CANDIDATO, preencha TODOS os campos OBRIGATÓRIOS (não deixe NENHUM null quando o método exigir):
{
  "order": 0,
  "install_method": "chocolatey | zip | msi | exe",
  "display_name": "Nome legível p/ UI (ex: Python 3.11)",
  "version": "3.11.8",
  "package_name": "Apenas se método=chocolatey (ex: python311) senão null",
  "download_url": "Apenas se método=zip/msi/exe. URL DIRETA, não link de página HTML.",
  "install_path": "Apenas se método=zip/msi/exe. Pasta alvo em C:\\ (ex: C:\\Python311)",
  "binary_path": "CAMINHO COMPLETO OBRIGATÓRIO DO EXECUTÁVEL PARA VALIDAÇÃO FINAL (ex: C:\\Python311\\python.exe)",
  "env_vars": [
    { "name": "JAVA_HOME", "value": "C:\\Java\\jdk-19", "scope": "Machine", "add_to_path": false }
  ],
  "install_args": "/quiet /norestart ... (null se não precisar)"
}

RETORNO: APENAS um JSON válido, sem ```markdown```, sem explicações, no formato:
{
  "parsed": { "software_nome": "...", "versao_desejada": "...", "arquitetura": "x86_64" },
  "candidates": [
    { candidato_0_order_0 },
    { candidato_1_order_1 },
    ... sempre exatamente 5, até que alguns métodos não existam (repita o melhor com pequenas variações de versão para chegar a 5)
  ]
}

Regras críticas gerais:
- binary_path é SEMPRE OBRIGATÓRIO em todos os candidatos, sem exceção.
- Para chocolatey: package_name obrigatório. binary_path um caminho razoável.
- Para zip/msi/exe: download_url + install_path + binary_path OBRIGATÓRIOS.
- Prefira URLs diretos (terminando com .zip / .msi / .exe). NÃO apontar para "página de downloads" HTML.
- Em ambientes Windows da UFC / laboratórios educacionais, prefira instalar em C:\ (ex: C:\Python311) em vez de Program Files para evitar problemas de permissão.
```

## 1.7 Tratamento de erros / timeout

| Situação | Ação |
|---|---|
| LLM timeout (>15s) | Abortar chamada, marcar resolved=False, enabled=0, description "LLM demorou demais. Tente novamente ou cadastre manualmente." |
| LLM retornou JSON inválido | 3 tentativas com retry + instrução "corrija o JSON". Se falhar tudo, mesma ação acima. |
| Todos os 5 candidatos falharam no sandbox | `final_error` concatena as 5 `failure_reason`. Marca enabled=0. |
| Menos de 5 candidatos no JSON | Preenche restante com candidatos heurísticos cópia do primeiro com versões fallback. Nunca deixa menos de 5. |
| **RAG fonte #1 Choco: HTTP 4xx/5xx / timeout / erro de parse** | loga warning, appende "Chocolatey: {msg}" em ctx.errors, **não aborta** a etapa. DDG continua, e o LLM usa apenas o que funcionou. |
| **RAG fonte #2 DDG: HTTP 429 / rate-limit / timeout** | mesmo pattern: `DuckDuckGo: HTTP 429 rate-limit` em ctx.errors. LLM prompt recebe seção com "DuckDuckGo indisponível". Sem crash. |
| **RAG: httpx não instalado (problema de requirements)** | `ctx.errors.append("httpx não disponível")`. Resolução continua sem RAG. |
| **RAG: descrição de falha do ToolResolverAgent fica > 512 chars (limite Pydantic)** | usa helper `_truncate_description(s, max=480) + "…"` em `finally: mark_resolving(False)` para evitar loop infinito `resolving=True`. |

---

# 2. Alterações no SyncService (app/sync/service.py)

Hoje o fluxo é:

```
start_sync(machine_uuid, ...)
  ├─ validações (user auth, bootstrap, ansible_ready, running)
  ├─ cria sync_job status=waiting
  ├─ regenera inventory.yml
  ├─ runner.run_playbook("default_profile", ...)   # ← hardcoded
  └─ atualiza progresso → 100% ou 90% + diagnóstico
```

## 2.1 Novo fluxo com Playbook Dinâmico

```
start_sync(machine_uuid, current_user, ...)
  ├─ [1] validações (mesmas de antes)
  ├─ [2] playbook_tools_repo.upsert_default_seed_for_user(current_user.id)   # idempotente
  │
  ├─ [3] CARREGA LISTA DE FERRAMENTAS
  │     tools_all   = repo.list_tools(current_user.id, enabled_only=False)
  │     tools_sync  = [t for t in tools_all if t.enabled]
  │
  ├─ [4] VALIDAÇÕES DO PLAYBOOK
  │     if len(tools_sync) == 0:
  │         abortar 400 "Nenhuma ferramenta ativada. Vá em Configurações."
  │     first = tools_sync[0]
  │     if not (first.fixed and first.name == "chocolatey" and first.order == 0):
  │         abortar 400 "Playbook inválido: Chocolatey (fixed ordem 0) ausente."
  │
  ├─ [5] GERA PLAYBOOK DINÂMICO
  │     generator = DynamicPlaybookGenerator(SYNCLAB_PLAYBOOKS_DIR, current_user.id, machine_uuid)
  │     generated = generator.generate(tools_sync)
  │     → generated.warnings são adicionados ao sync_job.logs.
  │
  ├─ [6] CRIA sync_job status=waiting
  │     Extra fields sugeridos para o sync_job agora:
  │       playbook_dinamico_path  TEXT
  │       playbook_total_tasks   INTEGER
  │       playbook_tool_ids      TEXT   (JSON array ids)
  │
  ├─ [7] regenera inventory.yml (mesmo que antes)
  │
  ├─ [8] EXECUTA
  │     runner.run_playbook(
  │         playbook_path=str(generated.path),   # ← AGORA PASSAMOS O PATH DIRETO
  │         ...
  │     )
  │
  ├─ [9] FINALIZAÇÃO
  │     Se exit_code=0 → progresso=100, completed
  │     Se exit_code=1/2/4 → diagnóstico. Novos campos no diagnóstico:
  │       perfil=dinamico
  │       quantidade_ferramentas=len(tools_sync)
  │       playbook_arquivo=basename(generated.path)
  │       falha_ferramenta=??? (parsing do stdout para encontrar bloco que correspondeu a uma tool)
  │
  └─ [10] LIMPEZA
        generated.clean_up()   # apaga o yml temporário (logs já estão salvos)
```

## 2.2 Campo extra no diagnóstico: `falha_ferramenta`

Quando o Ansible retorna `exit_code != 0`, fazemos um parsing do `stdout_lines` para encontrar:

```
TASK [[X] Validar Python 3.11 ...]
****************
fatal: [host]: FAILED! => ...
```

Aqui `[X]` corresponde à `order` da ferramenta. Fazemos `tools_sync[X-1]` ou um mapa `order → tool` e extraímos o nome → adicionamos ao diagnóstico. Isso permite o frontend exibir **"A ferramenta Python 3.11 falhou — clique aqui para editar o playbook"**.

## 2.3 Threading / Concorrência

O `_running_syncs` dict em memória continua funcionando exatamente como hoje. A thread background que roda o Ansible só tem **passos a mais no começo** (carregar tools → gerar YAML), não muda a semântica de `running` nem de checkpoint de progresso.

---

# 3. Registro no startup (Lifespan FastAPI)

No startup da aplicação:
```python
# app/core/lifespan.py ou app/main.py lifespan
@app.on_event("startup")  # ou lifespan async
async def startup():
    ...
    # Garante que TODO usuário cadastrado já tenha pelo menos o seed (Chocolatey + Java 19)
    from app.playbook_tools.repository import PlaybookToolsRepository
    from app.auth.repository import UserRepository

    users = UserRepository().list_all_ids()
    repo  = PlaybookToolsRepository()
    for uid in users:
        repo.upsert_default_seed_for_user(uid)
```

Isso evita o caso em que um usuário existe desde antes da feature ser lançada e em sua primeira sincronia "não tem ferramentas nenhuma".

---

# 4. Ordem de implementação recomendada

1. **Schemas + Repository + init_db()** — mais rápido, valida CRUD primeiro no Swagger.
2. **API router (9 endpoints)** — testar tudo no `/docs` com login.
3. **DynamicPlaybookGenerator** — testar `render_yaml_only()` com seed, garantir syntax-check.
4. **SyncService alterado** → agora a sincronia real já pega o YAML dinâmico (mesmo sem Mini Agent, pois temos seed).
5. **Frontend integrar queries (settings.index.tsx)** → remover mocks.
6. **ToolResolverAgent (LLM + sandbox)** → etapa final, adiciona a mágica.

Os passos 1–4 já entregam **a funcionalidade end-to-end funcionando**: usuário adiciona manualmente via Swagger ou modal frontend, gera playbook, sincroniza. O Mini Agent deixa só a UX mais rápida.
