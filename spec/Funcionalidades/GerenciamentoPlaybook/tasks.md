# Tasks — Gerenciamento Dinâmico de Playbook

## Objetivo

Implementar a funcionalidade que permite que **qualquer usuário autenticado** (não só o administrador) **monte o seu próprio perfil de sincronia** escolhendo quais ferramentas quer instalar nas máquinas.

Ao final, o fluxo do usuário será:

> Entro no SyncLab → Aba **Configurações** → Digito "Python 3.11" + Enter → Removo o Git → Reordeno a lista → Vou para a aba **Painel/Sincronia** → Clico **Sincronizar máquina** → A minha máquina recebe EXATAMENTE as ferramentas que eu selecionei, na ordem que defini, instaladas via Ansible.

O playbook não é mais um arquivo `default_profile.yml` hardcoded. Ele é **gerado dinamicamente** a cada sincronia a partir do banco de dados.

---

# O que JÁ FOI CONCLUÍDO (Frontend / Interface)

## Etapa 0 — UI de Configurações (Settings)

- [x] Renomear menu **Administração** → **Configurações** no `AppHeader`.
- [x] Remover seção **"Área reservada ao administrador"** (agora qualquer usuário autenticado acessa).
- [x] Remover card **"Usuários"** da página.
- [x] Remover seção **"Usuários recentes"** do final da página.
- [x] Remover seção **"Aplicar playbooks / sincronia em massa"** do final da página.
- [x] Criar página principal **/settings** integrada (sem sub-rota separada).
- [x] Implementar **barra de input** para adicionar ferramenta digitando o nome + Enter.
- [x] Prevenção de duplicatas ao adicionar (valida nome + display name).
- [x] Simulação local de **"resolvendo"** (spinner, texto em itálico) durante ~1.8s após adicionar.
- [x] Lista de ferramentas com:
  - [x] Ordem de execução (setas ↑↓ para reordenar)
  - [x] Badge `Fixo · Ordem 0` para o Chocolatey (bloqueia editar/remover/reordenar)
  - [x] Badge de método de instalação (Chocolatey / ZIP Portable / MSI / Executável)
  - [x] Versão
  - [x] Caminhos (pacote, binário, pasta de instalação) com tooltips
  - [x] Variáveis de ambiente (`JAVA_HOME=C:\Java\jdk-19.0.2`)
  - [x] Switch **Ativar/Desativar** ferramenta
  - [x] Botões Editar / Remover
- [x] 4 cards de resumo no topo: **Ferramentas, Máquinas, Inventário, Playbook** (estado OK / resolvendo).
- [x] Empty states: sem máquinas, sem ferramentas.
- [x] Lista de **Máquinas cadastradas** (tabela com status, Ansible pronto, Bootstrap etc) mantida na página.
- [x] Build frontend passa (`npx tsc --noEmit` + `npm run build`).

---

# O que AINDA FALTA (para ser 100% executável e funcional)

---

## Etapa 1 — Banco de Dados (SQLite)

Arquivo alvo: `vm-connect-api/app/database.py` → função `init_db()`.

- [ ] Criar tabela **`playbook_tools`** (CREATE TABLE IF NOT EXISTS). Colunas:
  - [ ] `id TEXT PRIMARY KEY` (UUID)
  - [ ] `user_id INTEGER NOT NULL` (FK → `users.id`) — pois cada usuário configura SEU playbook
  - [ ] `name TEXT NOT NULL` (slug: `python311`, `nodejs`, `chocolatey`)
  - [ ] `display_name TEXT NOT NULL` (legível: "Python 3.11")
  - [ ] `description TEXT`
  - [ ] `version TEXT`
  - [ ] `install_method TEXT NOT NULL CHECK (install_method IN ('chocolatey','zip','msi','exe'))`
  - [ ] `package_name TEXT` (apenas se método = chocolatey / msi que tem pacote)
  - [ ] `download_url TEXT` (apenas se método = zip / exe / msi baixável)
  - [ ] `install_path TEXT` (pasta de instalação alvo, ex: `C:\Java\jdk-19.0.2`)
  - [ ] `binary_path TEXT NOT NULL` (caminho COMPLETO do executável para validação final)
  - [ ] `enabled INTEGER NOT NULL DEFAULT 1` (0/1)
  - [ ] `order INTEGER NOT NULL DEFAULT 0` (ordem de execução, começa em 0 para o Chocolatey)
  - [ ] `fixed INTEGER NOT NULL DEFAULT 0` (1 = não pode editar/remover/reordenar → só Chocolatey)
  - [ ] `resolving INTEGER NOT NULL DEFAULT 0` (1 enquanto ToolResolverAgent estiver rodando no backend)
  - [ ] `sandbox_attempts INTEGER DEFAULT 0` (quantas vezes o Mini Agent tentou resolver no sandbox)
  - [ ] `last_resolved_at TEXT` (ISO 8601)
  - [ ] `created_at TEXT NOT NULL DEFAULT (datetime('now'))`
  - [ ] `updated_at TEXT NOT NULL DEFAULT (datetime('now'))`
  - [ ] `UNIQUE(user_id, name)` → mesmo usuário não pode ter duas ferramentas com o mesmo slug
- [ ] Criar tabela **`playbook_tool_env_vars`** (uma ferramenta pode ter múltiplas vars):
  - [ ] `id TEXT PRIMARY KEY`
  - [ ] `tool_id TEXT NOT NULL` (FK → `playbook_tools.id` ON DELETE CASCADE)
  - [ ] `name TEXT NOT NULL` (ex: `JAVA_HOME`)
  - [ ] `value TEXT NOT NULL` (ex: `C:\Java\jdk-19.0.2`)
  - [ ] `scope TEXT NOT NULL DEFAULT 'Machine' CHECK (scope IN ('Machine','User'))` → onde a var é setada
  - [ ] `add_to_path INTEGER NOT NULL DEFAULT 0` (1 = também deve entrar no PATH do sistema)
- [ ] Criar índice `INDEX idx_playbook_tools_user_order ON playbook_tools(user_id, order)`.
- [ ] **Seed obrigatório no primeiro startup**: inserir automaticamente o **Chocolatey (fixed=1, order=0)** para todo usuário novo. Se o usuário já existir e não tiver nenhuma ferramenta, inserir Chocolatey + Java 19 como defaults iniciais.
- [ ] Atualizar `Repository` em `app/core/` (ou criar módulo `app/playbook_tools/repository.py`) com CRUD:
  - [ ] `list_tools(user_id)` ordenado por `order` ASC
  - [ ] `get_tool(tool_id, user_id)`
  - [ ] `create_tool(user_id, PlaybookToolCreate)` + inserir `env_vars[]`
  - [ ] `update_tool(tool_id, user_id, PlaybookToolUpdate)` + upsert `env_vars[]`
  - [ ] `delete_tool(tool_id, user_id)` (falhar se `fixed=1`)
  - [ ] `toggle_tool(tool_id, user_id, enabled: bool)` (falhar se `fixed=1` e tentar desativar)
  - [ ] `reorder_tools(user_id, list[(tool_id, new_order)])` → transação em lote
  - [ ] `mark_resolving(tool_id, on=True)` → atualiza `resolving` e `last_resolved_at`
  - [ ] `upsert_default_seed_for_user(user_id)` → idempotente (roda só se o usuário não tiver tools)

---

## Etapa 2 — Schemas Pydantic

Arquivo alvo: `vm-connect-api/app/schemas.py` (ou `app/playbook_tools/schemas.py`).

- [ ] Enum `InstallMethod(str, Enum)` = `chocolatey | zip | msi | exe`.
- [ ] `PlaybookEnvVarBase` (`name`, `value`, `scope="Machine"`, `add_to_path=False`).
- [ ] `PlaybookEnvVarResponse` (extends Base + `id`).
- [ ] `PlaybookToolBase`:
  - Campos obrigatórios que sempre aparecem: `name`, `display_name`, `install_method`, `binary_path`
  - Campos opcionais: `description`, `version`, `package_name`, `download_url`, `install_path`, `enabled=True`
  - Lista aninhada: `env_vars: list[PlaybookEnvVarBase] = []`
- [ ] `PlaybookToolCreate extends PlaybookToolBase`:
  - Opcional: `order`, `fixed`, `resolving` (o backend decide/atualiza)
  - **Regra**: se `fixed=True` e não é o Chocolatey → bloquear (400)
- [ ] `PlaybookToolResolveRequest`:
  - **Apenas** o nome bruto digitado pelo usuário: `raw_input: str` (ex: `"Python 3.11"`)
  - Opcional: `user_hints: list[str]` (ex: `["choco", "nao use zip", "versao 3.11"]`)
- [ ] `PlaybookToolUpdate`:
  - **Todos** os campos opcionais (`Optional[]`) — update parcial.
  - Pode alterar `enabled`, `description`, `version`, `install_method`, `package_name`, URLs, caminhos, `env_vars[]` (troca toda a lista, não merge)
- [ ] `PlaybookToolReorderItem` → `tool_id: str + new_order: int`.
- [ ] `PlaybookToolReorderRequest` → `items: list[PlaybookToolReorderItem]` (deve cobrir TODAS as ferramentas do usuário ou lançar 400).
- [ ] `PlaybookToolResponse extends PlaybookToolBase`:
  - `id`, `user_id`, `order`, `fixed`, `resolving`, `sandbox_attempts`, `last_resolved_at`, `created_at`, `updated_at`
  - `env_vars: list[PlaybookEnvVarResponse]`
  - Método de classe `from_db_row()` + anexar `env_vars`.
- [ ] `PlaybookToolListResponse` → `tools: list[PlaybookToolResponse] + summary{total:int, enabled:int, fixed:int}`.
- [ ] **Validações Pydantic**:
  - [ ] Se `install_method == 'chocolatey'` → `package_name` é **obrigatório** (não pode None).
  - [ ] Se `install_method in ('zip','msi','exe')` → `download_url` é **obrigatório**.
  - [ ] `binary_path` é **sempre** obrigatório (caminho físico completo da validação final).
  - [ ] `add_to_path=True` → `value` tem que ser um caminho de **pasta** (termina com `\bin`? ou só pasta não vazia) — deixar o backend validar.

---

## Etapa 3 — API REST (FastAPI, prefixo obrigatório `/api/v1/`)

Arquivo novo: `vm-connect-api/app/playbook_tools/router.py`. Registrar em `app/main.py` → `app.include_router(playbook_tools.router, prefix="/api/v1/playbook", tags=["Playbook Dinâmico"])`.

**Todas as rotas exigem usuário autenticado** (`require_authenticated_user`). Sem rota pública. Todas as operações escopam por `current_user.id` (usuário não vê/edita ferramentas de outro).

| # | Método | Rota | Status HTTP | O que faz | Regras / validações |
|---|---|---|---|---|---|
| 1 | `GET` | `/api/v1/playbook/tools` | 200 | Lista **TODAS** as ferramentas do usuário logado, ordenadas por `order ASC`. | Inclui `env_vars[]` aninhadas. Inclui Chocolatey mesmo se desativado (mas fixed). Retorna 401 se sem sessão. |
| 2 | `POST` | `/api/v1/playbook/tools` | 201 (Created) | Cria uma ferramenta **MANUAL** (usuário preencheu tudo num modal). | Valida schemas `PlaybookToolCreate`. `order` default = próximo disponível. Seed de env_vars. Retorna `PlaybookToolResponse` completo. |
| 3 | `POST` | `/api/v1/playbook/tools/resolve` | **202 Accepted** | Dispara o **ToolResolverAgent (Mini Agent LLM)** em background. O usuário só digitou o nome (ex: `"Python 3.11"`). | Cria row com `resolving=1` imediatamente, dispara thread background → depois de ~2-10s atualiza a row com todos os campos resolvidos e `resolving=0`. Retorna `PlaybookToolResponse` parcial (id + nome + resolving=True + order). Se já existir slug duplicado para esse usuário → 409 Conflict. |
| 4 | `POST` | `/api/v1/playbook/tools/{tool_id}/resolve` | 202 Accepted | **Re-dispara** o Mini Agent para uma ferramenta que já existe (usuário clicou em "Tentar descobrir de novo"). | Bloqueia se `fixed=1`. Atualiza `sandbox_attempts = sandbox_attempts + 1`. |
| 5 | `PATCH` | `/api/v1/playbook/tools/{tool_id}` | 200 OK | Update PARCIAL de uma ferramenta. Usado para: toggle enable, editar manualmente, ajustar paths, trocar método. | Aceita `PlaybookToolUpdate` (tudo opcional). Se `fixed=1` e o payload tenta mudar `order`, `name`, `install_method`, ou `fixed=False` → 403 Forbidden (ou 400) + mensagem "Ferramenta fixa não permite este ajuste". Atualiza `updated_at`. Faz upsert de `env_vars[]` se a lista foi enviada (deleta as antigas e insere novas). |
| 6 | `DELETE` | `/api/v1/playbook/tools/{tool_id}` | 204 No Content | Remove a ferramenta do playbook. | Bloqueia SEMPRE se `fixed=1` → 403 + "Ferramenta fixa (Chocolatey) não pode ser removida. Use o switch de desativar se precisar." (OBS: o switch do Chocolatey também deve estar bloqueado? Discutir: por enquanto `fixed=1` **não deixa nem desativar** — o Chocolatey é pré-requisito de todos os outros métodos.) |
| 7 | `POST` | `/api/v1/playbook/tools/reorder` | 200 OK | Atualiza a **ordem de execução** em lote. | Payload = `{"items":[{"tool_id":"...", "new_order": 1}, ...]}`. Valida: 1) Todos os tool_ids pertencem ao usuário. 2) `new_order` vai de 0 → N-1 sem gaps. 3) A ferramenta com `fixed=1` (Chocolatey) **sempre tem que ficar em new_order=0**. Se alguém tentar reordenar o Chocolatey para outra posição → 400. Executa em transação SQL. Retorna a lista reordenada completa (`PlaybookToolListResponse`). |
| 8 | `POST` | `/api/v1/playbook/tools/preview-yaml` | 200 OK | **Não persiste nada**. Apenas gera o playbook YAML dinâmico (igual o que seria gerado em uma sincronia) e retorna como string. Usado no botão "Visualizar YAML gerado". | Lê `enabled=1` do usuário, gera YAML temporário em memória, retorna `{"playbook_yaml": "...", "total_tasks": X, "tools_incluidas": [...]}`. **Não precisa validar conexão, nem tem side effects**. |
| 9 | `POST` | `/api/v1/playbook/tools/reset-defaults` | 200 OK | **Hard reset**: apaga TUDO que é `fixed=0` desse usuário e re-insere seed: Chocolatey (fixo, ordem 0) + Java 19 (ordem 1). | Útil para recuperar estado inicial. Retorna a lista final de tools. |

### Outras validações gerais

- [ ] Todas as rotas usam `Depends(require_authenticated_user)` → `current_user`.
- [ ] Todo `tool_id` passado em path param é validado: 1) row existe? 404. 2) row pertence ao `current_user.id`? 403 Forbidden se não.
- [ ] O Router **deve** registrar um `lifespan` (ou integrar no existente em `core/lifespan.py`) que ao iniciar o backend roda o seed do Chocolatey+Java19 para todos os usuários que não tiverem ferramentas.

---

## Etapa 4 — ToolResolverAgent (Mini Agent LLM + Sandbox)

Arquivos novos: `vm-connect-api/app/playbook_tools/resolver_agent.py` + `vm-connect-api/app/playbook_tools/sandbox.py`.

### 4.1 ToolResolverAgent — Fluxo

Quando o usuário digita `"Python 3.11"` na barra e clica Enter → POST /resolve. O Agent segue 8 passos:

1. [x] **ETAPA 0 — Fastpath known_tools** (opcional, executado PRIMEIRO para economizar RAG + LLM):
   - Catálogo hardcoded com 37 ferramentas comuns (Git, Python, Node.js, VSC, Java 19, Google Chrome, Mozilla Firefox, 7-Zip, Notepad++, VLC, Docker Desktop, Ruby, Netbeans, Blender, Postman, DBeaver, PHP, Wireshark, Eclipse Java/CPP, Code::Blocks, JetBrains Toolbox, Godot, Unity Hub, MySQL Workbench, SQLiteBrowser, FileZilla, LibreOffice, OBS, Audacity, GIMP, Inkscape, VirtualBox, Vagrant, etc.).
   - Match parcial por nome: se acertar → retorna 1 candidato e PULA as etapas 1..6 (RAG, LLM, sandbox).
   - **Regra**: se `len(fastpath_candidates) == 0` → segue para ETAPA RAG.
2. [x] **ETAPA RAG — Retrieval-Augmented Generation (busca de internet em tempo real) SÓ se fastpath falhou**:
   - **Fonte #1 — Chocolatey Community (scrape HTML)**: `GET https://community.chocolatey.org/packages?q=<QUERY>&sortOrder=relevance`. Parse cards `<li class="package-listing" data-package-id data-package-version>` + `.package-listing-title` + `.package-listing-description`. Top 10 hits ordenados por (starts-with query, contains query).
   - **Fonte #2 — DuckDuckGo HTML search (scrape HTML)**: `GET https://html.duckduckgo.com/html/?q=<QUERY+windows+download+x64+.exe+.msi+.zip+portable>&s=0`. Parse de `.result__a` e `.result__url` + decode do campo `?uddg=<URL_ENCODED>` (redirect DDG). Top 5 URLs reais.
   - **Aggregator safe** (`_rag_collect_context`): **nunca levanta exception**. Quaisquer erros de rede/parse → append em `.errors` e retorna `RagContext{0 hits, 2 errors}`. LLM continua.
   - **Logs**: `logger.info("[rag] raw=%r choco=%d web=%d erros=%d", ...)` para aparecer no container do backend.
3. [x] **Parse do input bruto** usando LLM: extrai `software_nome`, `versao_desejada`, `arquitetura(x86_64/x86)`, `sistema_alvo=Windows_amd64` (fixo), `preferencias[]` (ex: prefere Chocolatey, evita MSI com reboot etc).
4. [x] **Prompt LLM ATUALIZADO**: injeta o `rag_section` formatada com blocos `── PACOTES CHOCOLATEY ENCONTRADOS ──` e `── DOWNLOADS DIRETOS ENCONTRADOS NA WEB ──`. No final das regras: `Package_name SÓ pode ser UM DOS package_id ABAIXO. NÃO invente!` / `download_url SÓ pode ser UM DOS URLs acima. Não invente!`.
5. [x] **Montar 5 candidatos**: O Agent produz lista **ordenada** de até **5 candidatos** diferentes p/ mesma ferramenta (agora usando package_ids / URLs REAIS da busca RAG quando disponíveis).
6. [x] **Testar cada candidato no Sandbox (ordem de prioridade)**: idem (HEAD/GET na URL, extensão correta, Content-Length heurística). `sandbox_attempts += 1` por tentativa.
7. [x] **Persistir o vencedor**: idem. `description` agora indica se foi `via known_tools` / `via llm (com RAG: choco=X web=Y)` / `falhou: editar manualmente`.
8. [x] **Se NENHUM dos 5 candidatos passar** → marcar `resolving=0` mas `enabled=0` + description detalhada + `finally: mark_resolving(False)` + `_truncate_description(≤512 chars Pydantic max_length)` para não dar loop inf.

### 4.2 Integração LLM

- [x] Usar `get_llm_config` (OpenAI por padrão; suportar Anthropic e Gemini também como fallback). Modelo padrão usado: `gpt-4o-mini` (via `OPENAI_MODEL` no `.env`).
- [x] **NÃO** chamar LLM no "hot path" da sincronização real — somente durante create / resolve.
- [x] Prompt: contém placeholder `{rag_section}` com os dados da busca de internet e instruções "não invente package_id / URL". O RAG popula a seção ANTES do template ser interpolado.
- [x] Tratar timeouts do LLM: após 15s sem resposta, marcar ferramenta como "falhou resolução" e pedir edição manual.
- [x] Fallback resiliente para JSON da LLM: 3 níveis → (1) `json.loads`; (2) regex extrair `{ candidates: [...] }` se markdown ```json estiver envolta; (3) regex buscar por listas de `{ "order":0, "install_method":...}`. Nunca aborta antes de tentar os 3.

### 4.3 Testes da camada RAG (obrigatórios, já implementados)

Arquivo: `tests/playbook_tools/test_resolver_agent.py` classe `TestResolverRAG` (9 testes):
- [x] `test_rag_context_prompt_section_formatada` → RAG monta `to_prompt_section()` com cabeçalhos, package IDs e URLs.
- [x] `test_formata_choco_hit_line_sem_crash_version_none` → Hit Chocolatey com version="" não crasha o format_prompt_line.
- [x] `test_formata_web_hit_line_sem_snippet` → WebHit com title="" não crasha.
- [x] `test_rag_search_chocolatey_parse_html_cards` → Mock httpx retorna CHOCO_HTML_SAMPLE (cards `<li class="package-listing" data-package-id=…>`). Parsing retorna sidefx-houdini / altium-designer do sample.
- [x] `test_rag_search_duckduckgo_extrai_urls` → Mock httpx retorna DDG_HTML_SAMPLE, extrai links `result__a` com `uddg=` decode → wikipedia link + sidefx.com link aparecem em `hits`.
- [x] `test_rag_collect_context_nao_levanta_exception_mesmo_sem_httpx` → Se `httpx is None`, aggregator retorna `RagContext(errors=[…])` sem crashar.
- [x] `test_fastpath_nao_chama_rag_para_ferramenta_conhecida` → Spy `_rag_collect_context`: ao adicionar "Git" cai direto em known_tools, contador spy=0.
- [x] `test_rag_chamado_quando_fastpath_falha` → Ferramenta inventada "SuperFerramentaXYZ123 UFC Lab 2099 NaoExiste" = fastpath None; `_rag_collect_context` chamado ≥1 vez.
- [x] `test_prompt_inclui_resultados_rag` → Mock `_rag_collect_context` retorna package_id zbrush-2025 e url maxon.net. O prompt gerado pelo `_try_llm_generate_candidates` contém ambos substrings LITERALMENTE.
- [x] pytest `tests/playbook_tools` inteiro = **53 passed, 0 failed** (20.08s). 9 testes RAG + 7 resolver + 10 known_tools + 16 repository + 14 generator.
- [x] `ansible_lint_check.py` / DynamicPlaybookGenerator ainda passa: 1 play 14 tasks nomeadas + módulos Ansible válidos.


---

## Etapa 5 — Playbook Dinâmico (Gerado a cada sincronia)

Arquivos alterados: `app/sync/service.py`, `app/ansible/runner.py`.
Arquivos novos: `app/playbook_tools/generator.py` (gerador do YAML).

### 5.1 Regra do fluxo alterado

**ANTIGO**: `SyncService.start_sync()` carregava `default_profile.yml` hardcoded e o rodava.

**NOVO**: `SyncService.start_sync()` **antes de rodar Ansible**:
1. [ ] Busca do SQLite **todas as ferramentas `enabled=1`** do usuário que iniciou a sincronia, **ordenadas por `order ASC`**.
2. [ ] Se a lista estiver vazia → **aborta a sincronia com HTTP 400 + mensagem "Nenhuma ferramenta ativada no seu playbook. Vá para Configurações e ative o Chocolatey pelo menos."**
3. [ ] **Validação obrigatória**: a lista **DEVE** conter o Chocolatey (fixed=1, order=0) ativado. Se alguém conseguiu desativar (mesmo com todos os bloqueios), bloqueia aqui também: 400 + "Chocolatey é pré-requisito e deve estar ativado para a sincronia."
4. [ ] Passa a lista para **`DynamicPlaybookGenerator.generate(tools, user_id, machine_uuid)`** que:
   - Gera um YAML novo em disco: `SYNCLAB_PLAYBOOKS_DIR / f"user_{user_id}_machine_{machine_uuid}_{timestamp}.yml"`
   - Nome do play no YAML: `f"SyncLab · Perfil dinâmico do usuário {user_id}"`
   - `hosts: all` (pois usamos `--limit <MACHINE_UUID>` de qualquer forma)
   - `gather_facts: yes`
   - `tasks: [...]` na ORDEM exata de `order ASC`
5. [ ] Então o AnsibleRunner **roda ESSE arquivo dinâmico**, não mais `default_profile`.
6. [ ] Ao finalizar, opcionalmente apaga o arquivo (ou guarda para auditoria).

### 5.2 Templates de Task por método de instalação

Para cada ferramenta, o gerador do YAML gera um **bloco de tasks** conforme `install_method`. Todos os blocos terminam com uma **task de validação usando o caminho completo de `binary_path`**.

#### A. Método `chocolatey` (ordem ≥ 1, e Chocolatey já rodou em order=0)
```yaml
- name: Instalar <display_name> via Chocolatey (v<version>)
  win_chocolatey:
    name: "{{ package_name }}"
    state: present
    version: "{{ version if version else omit }}"
  register: choco_install

- name: Garantir PATH com <binary_path> para <display_name>
  win_path:
    elements:
      - "{{ install_path + '\\bin' if install_path else (binary_path | splitdrive | first + (binary_path | splitext | first) + '\\bin') }}"  # heurística
    scope: machine

- name: Validar instalação <display_name> (caminho completo)
  win_command: '"{{ binary_path }}" --version'
  register: validation
  changed_when: false
  failed_when: validation.rc != 0
```

#### B. Método `zip` (portable)
```yaml
- name: Criar pasta de destino para <display_name>
  win_file:
    path: "{{ install_path }}"
    state: directory

- name: Baixar <display_name> ZIP portable
  win_get_url:
    url: "{{ download_url }}"
    dest: "{{ ansible_env.TEMP }}\\{{ name }}.zip"
    force: no
  register: download

- name: Extrair ZIP <display_name>
  win_unzip:
    src: "{{ download.dest }}"
    dest: "{{ install_path }}"
    creates: "{{ binary_path }}"

- name: Variáveis de ambiente <display_name> (env_vars)
  win_environment:
    name: "{{ env.name }}"
    value: "{{ env.value }}"
    level: "{{ env.scope }}"
  loop: "{{ env_vars }}"
  loop_control: { loop_var: env }

- name: PATH <display_name> (add_to_path)
  win_path:
    elements:
      - "{{ env.value }}\\bin"  # ou outras regras por ferramenta
    scope: machine
  when: env.add_to_path

- name: Validar <display_name> via caminho completo
  win_command: '"{{ binary_path }}" --version'
  register: validation
  changed_when: false
  failed_when: validation.rc != 0
```

#### C. Método `msi` / `exe`
Similar ao ZIP, mas troca a etapa de extrair por:
```yaml
- name: Instalar MSI <display_name> /quiet
  win_package:
    path: "{{ download.dest }}"  # ou chocolatey se for pacote
    state: present
    arguments: '/quiet /norestart ALLUSERS=1 INSTALLDIR="{{ install_path }}"'
    expected_return_code: [0, 3010]  # 3010 = "sucesso, precisa reiniciar" → aceitamos mas não reiniciamos
```

#### D. Bloco ESPECIAL do Chocolatey (fixed=1, order=0, SEMPRE vem primeiro)
- Deve usar o task do `_write_default_playbook()` que já existe em `runner.py`: instala via PowerShell script e tem fallback de GitHub ZIP se o repositório oficial estiver fora.
- **O Chocolatey não depende de ele mesmo** (óbvio), então sua task de validação é `Test-Path choco.exe` + `& $fullPath --version`.
- Todas as outras ferramentas de método chocolatey **só são geradas no YAML se a ordem for > 0 E Chocolatey estiver enabled=1** (validamos antes).

### 5.3 Fallbacks no Playbook

- [ ] **Chocolatey**: manter os fallbacks do default_profile atual (ps1 + ZIP GitHub) — não mudar, é testado.
- [ ] **Java 19**: manter os 8 fallbacks de nomes de pacote Chocolatey (`microsoft-openjdk19 → zulu17`) e o fallback final do ZIP direto — **quando o usuário adicionar Java 19 via Mini Agent, esses fallbacks devem entrar no YAML**; para outras ferramentas, só temos 1 método (o que o resolver elegeu como vencedor dos 5 candidatos).

---

## Etapa 6 — Sincronia: adaptar SyncService e AnsibleRunner

### 6.1 SyncService (`app/sync/service.py`)

- [ ] Alterar assinatura / começo de `start_sync()`:
  - Receber `current_user` também (ou pegar de `sync_job.user_id`).
  - `tools_list = playbook_tools_repo.list_tools(user_id, enabled_only=True)`.
  - Validar lista não-vazia + Chocolatey está ativado e é o primeiro (400 se falhar).
- [ ] Chamar `DynamicPlaybookGenerator(tools_list, user_id, machine_uuid).write_playbook()` → recebe um `playbook_path` dinâmico.
- [ ] Passar **esse** `playbook_path` pro `runner.run_playbook(**kwargs, playbook_path=...)` (alterar assinatura do AnsibleRunner também — hoje ele recebe só o nome e junta com um diretório base; tem que aceitar path absoluto também).
- [ ] **Logs / diagnóstico**: no `_summary_from_result()` adicionar linha `perfil=dinamico` + `quantidade_ferramentas=5` + `playbook_arquivo=user_1_machine_uuid_...yml` para auditoria.
- [ ] **Progresso checkpoints**: hoje são 0→10→25→35→50→65→85→90→100. Fazer o checkpoint 50 ser após `setup_inicial + Chocolatey + tasks das outras 50%`. Simplificar por enquanto: manter os mesmos %, mas adicionar `ferramenta_X_instalada` nos logs de progresso.

### 6.2 AnsibleRunner (`app/ansible/runner.py`)

- [ ] Alterar `run_playbook()`: hoje recebe `playbook_name="default_profile"` e busca em `SYNCLAB_PLAYBOOKS_DIR / name + .yml`. Alterar para aceitar `playbook_path: Optional[str] = None`:
  - Se `playbook_path` vier → usa ele diretamente (playbook dinâmico).
  - Se não vier → usa a lógica antiga (compatibilidade com algum teste antigo, ou fallback).
- [ ] No `_summary_from_result` (no runner ou no sync service, onde estiver) detectar quando falhou uma task de ferramenta específica e colocar no diagnóstico: `falha_ferramenta=Python 3.11 método=chocolatey erro=...`.

---

## Etapa 7 — Frontend: integrar API e remover mocks

Arquivos: `vm-connect-hub/src/api/playbookTools.ts` (novo) + `vm-connect-hub/src/routes/settings.index.tsx` (alterar).

### 7.1 Camada de API (`src/api/playbookTools.ts`) — React Query

- [ ] `usePlaybookToolsQuery()` → `GET /api/v1/playbook/tools`. StaleTime 30s. **Usar em /settings**.
- [ ] `createToolMutation()` → `POST /api/v1/playbook/tools` (criação manual por modal).
- [ ] `resolveToolMutation(raw_input: str)` → `POST /api/v1/playbook/tools/resolve`.
  - Após sucesso: re-dispara `playbookToolsQuery` em loop a cada 2s enquanto a nova ferramenta estiver `resolving=true`, até ficar resolvida (polling de no máximo 20s). Ou usar Websocket se já existir — por enquanto polling.
  - Mostrar toast "Resolvendo automaticamente…".
- [ ] `updateToolMutation(tool_id, payload)` → `PATCH /api/v1/playbook/tools/{id}`.
- [ ] `toggleToolMutation(tool_id, enabled)` → atalho para update com `{enabled: true/false}`.
- [ ] `deleteToolMutation(tool_id)` → `DELETE ...` (invalidar cache).
- [ ] `reorderToolsMutation(items: [{tool_id, new_order}])` → `POST /api/v1/playbook/tools/reorder`.
- [ ] `rerunResolveMutation(tool_id)` → `POST /api/v1/playbook/tools/{id}/resolve`.
- [ ] `previewYamlMutation()` → `POST /api/v1/playbook/tools/preview-yaml` (retorna YAML para mostrar num Dialog CodeBlock).
- [ ] `resetDefaultsMutation()` → `POST /api/v1/playbook/tools/reset-defaults`.

### 7.2 Alterar `settings.index.tsx` — remover `useState<seedTools>`

- [ ] Trocar `const [tools, setTools] = useState(seedTools)` por `const toolsQuery = usePlaybookToolsQuery()`.
- [ ] `handleAddTool` agora chama **`resolveToolMutation`** (não mais setTimeout fake), depois polling.
- [ ] `toggleTool` usa `toggleToolMutation`.
- [ ] `moveTool` faz um map de ordem e chama `reorderToolsMutation`.
- [ ] `removeTool` chama `deleteToolMutation`.
- [ ] Adicionar Skeletons / loaders: enquanto `toolsQuery.isLoading` → mostrar placeholders nos 4 cards + lista vazia com spinner.
- [ ] Tratar erros com `toast.error()` em todas as mutations.
- [ ] (Opcional) Adicionar botão "Visualizar playbook YAML" no topo do card de ferramentas que abre Dialog com o retorno de `previewYamlMutation` — útil para o usuário ver o que vai ser rodado antes de sincronizar.
- [ ] (Opcional) Adicionar botão "Resetar para padrão" que chama `resetDefaultsMutation`.

### 7.3 Tela de Sincronia (hoje em `/machines/{id}` ou `/dashboard` — onde tem o botão "Sincronizar")

NÃO precisa de alterações estruturais na UI de sincronia! (a API de start-sync continua a mesma). Mas convém:

- [ ] No **modal de confirmação antes de sincronizar** (se existir) ou no canto da tela, mostrar:
  - `Seu playbook: X ferramentas ativadas (Chocolatey, Java 19, Python 3.11, ...)`.
  - Pequeno aviso: "Altere a lista em Configurações se necessário antes de iniciar."
- [ ] Após sincronia terminar com **status failed**, se o diagnóstico disser `falha_ferramenta=Python 3.11`, mostrar um link direto: `Corrigir Python 3.11 no seu playbook` → navega para `/settings`.

---

## Etapa 8 — Integração End-to-End + Tratamento de Erros

- [ ] **E2E happy path real** num Windows lab:
  1. Login usuário comum (não admin).
  2. Ir para /settings.
  3. Confirmar que vem seed Chocolatey + Java 19.
  4. Adicionar "Python 3.11" via barra → aguardar resolver → fica verde OK.
  5. Desativar Java 19 (switch OFF).
  6. Reordenar Chocolatey 0, Python 1.
  7. Ir Painel → Sincronizar máquina.
  8. Acompanhar progresso até 100% completed.
  9. Na máquina alvo validar que tem `choco.exe`, `python.exe`, e NÃO tem `java.exe` (pois desativamos).
- [ ] Tratar:
  - [ ] Resolução LLM timeout → UI de edição manual.
  - [ ] Download da URL falhou durante playbook (ex: Python MSI saiu do ar).
  - [ ] Usuário clica em resolver 5x e todos os candidatos falharam → desativa e pede manual.
  - [ ] Ordem inconsistente (alguém editou ordem por 2 abas simultâneas) → retorno da API `reorder` 400 tem que explicar.
  - [ ] Fixed Chocolatey: todos os bloqueios (não remove, não desativa, não reordena) testados manualmente.
  - [ ] Conflito de slug: tentar adicionar "Python 3.11" duas vezes → 409.
- [ ] `AGENT.md`: atualizar Definition of Done da feature com esta task list.
- [ ] `spec/diario/2026-08-27.md`: registrar tudo o que foi entregue hoje.

---

## Etapa 9 — Testes

### Backend
- [ ] Testes unitários Repository: list/create/update/delete/toggle/reorder.
- [ ] Testes unitários DynamicPlaybookGenerator:
  - Lista 3 ferramentas → gera YAML com 3 blocos de task + ordem correta.
  - Sem Chocolatey → raise erro.
  - Lista vazia → raise erro.
- [ ] Testes unitários ToolResolverAgent: parse LLM fake, valida schema do JSON de resposta com Candidatos 1..5.
- [ ] Testes integração Router: `/resolve` retorna 202 + polling até `resolving=0`.

### Frontend
- [ ] `settings.index.tsx`: telas de loading, erro, sem ferramentas, resolvendo, lista completa, duplicação bloqueada, drag and drop reordenar (se houver no futuro).
- [ ] Interações reais com React Query + MSW (mock service worker).

### Ansible (manual)
- [ ] Gerar YAML dinâmico para Java 19 + Python 311 → rodar `ansible-playbook --syntax-check profile.yml` → SEM erros de sintaxe YAML (lembrar da regra do projeto sobre backspace / chars de controle).
- [ ] Rodar realmente em VM Windows lab → instalar as duas → validar binários via caminho completo.

---

# Critério de Conclusão (Funcional 100% executável)

A funcionalidade será considerada **CONCLUÍDA** quando:

1. ✅ Qualquer usuário autenticado (SIAPE 1234567, não só 0000000) consegue:
   - Entrar em `/settings` e ver a página sem o banner de "Área reservada ao administrador".
   - Digitar um nome de software (ex: "Node.js") no input e apertar Enter.
   - Ver a ferramenta entrar em "Resolvendo…", depois ficar OK com método, URL, caminhos preenchidos automaticamente.
   - Reordenar as ferramentas (exceto Chocolatey), ativar / desativar, editar, remover.
2. ✅ Ao ir para a aba Painel / Sincronia e iniciar uma sincronia na sua máquina:
   - O Backend **NÃO** roda mais o `default_profile.yml`.
   - Ele gera um novo YAML dinâmico com as ferramentas exatas que o usuário ativou, na ordem exata.
3. ✅ Ao término da sincronia (status completed):
   - A máquina alvo tem **EXATAMENTE** os binários correspondentes às ferramentas ATIVADAS no playbook do usuário, e NÃO tem os binários das ferramentas desativadas.
   - Se o usuário desativou o Java, ele NÃO foi instalado (mesmo que antes estivesse no perfil padrão).
4. ✅ O Chocolatey **sempre** está ativo e é instalado primeiro (ordem 0). Nenhuma UI ou API permite desativar / remover / reordenar o Chocolatey.
5. ✅ Todas as validações de duplicata, resolução falha, ordem inconsistente, falta de Chocolatey, permissões de usuário passam sem vazamento.
6. ✅ Builds e lint passam (frontend + backend) sem warnings.
7. ✅ `spec/diario/YYYY-MM-DD.md` atualizado + `AGENT.md` atualizado com as novas regras do Gerenciamento Dinâmico.
