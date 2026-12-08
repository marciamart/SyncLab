# Gerenciamento Dinâmico de Playbook (Funcionalidade — SPEC FINAL)

## Objetivo

Permitir que **qualquer usuário autenticado** (não apenas o SIAPE 0000000) monte seu próprio perfil de sincronia personalizado, adicionando, removendo, reordenando e ativando/desativando ferramentas.

O playbook executado pelo Ansible **não é mais um arquivo hardcoded** (`default_profile.yml`). Ele é **gerado dinamicamente em disco no início de cada sincronia**, a partir das ferramentas cadastradas pelo usuário no SQLite.

**Fluxo end-to-end (o que o usuário quer)**:

> Usuário entra no SyncLab → Aba **Configurações** → Digita o nome de uma ferramenta no input + Enter → Mini Agent resolve URL/método/caminhos → Lista atualizada em tempo real → Usuário pode desativar algumas, remover outras, mudar a ordem → Vai para **Painel / Sincronia** → Clica **Sincronizar Máquina** → O Ansible recebe o playbook DINÂMICO e instala na VM **exatamente** as ferramentas que o usuário configurou, na ordem exata.

---

## Contexto

Antes desta funcionalidade, a sincronia era "tudo ou nada": o `default_profile.yml` hardcodeado tinha Chocolatey + Java 19, e o usuário não tinha forma de alterar sem rebuildar o backend.

Com o **Gerenciamento Dinâmico de Playbook**, o modelo mental muda completamente:
- **Playbook** = lista de ferramentas que o usuário quer instalar na sua máquina.
- **Ferramenta fixa** = Chocolatey (ordem 0, obrigatória, pré-requisito de tudo; não pode ser desativada, removida, nem reordenada).
- **Todas as outras ferramentas** (Java 19, Python, Git, Node.js, Chrome, etc.) = **editáveis, removíveis, reordenáveis, ativáveis/desativáveis** pelo usuário.
- A LLM (Mini Agent / ToolResolverAgent) **só é usada no cadastro/edição de ferramentas**, para descobrir automaticamente método, URL, pacote, caminhos e variáveis de ambiente. Os dados são persistidos no SQLite. **NÃO há chamada de LLM durante a sincronia real (hot path)**.
- Fallbacks múltiplos para cada ferramenta: o Mini Agent testa até 5 candidatos diferentes no sandbox antes de eleger um vencedor.

---

## Atores

| Ator | Responsabilidade |
|---|---|
| **Usuário Autenticado** (qualquer SIAPE) | Acessa `/settings`, digita nome de ferramentas, reordena, ativa/desativa, clica em Sincronizar na tela de Máquinas. **NÃO precisa ser SIAPE 0000000**. |
| **Frontend (React / TanStack Router)** | Página `/settings` com input, lista, cards de resumo, diálogos de edição, integração React Query com polling para o Mini Agent resolver. |
| **Backend (FastAPI)** | CRUD de ferramentas no SQLite, `ToolResolverAgent` (LLM) rodando em thread background, `DynamicPlaybookGenerator` que monta o YAML antes de cada sync. |
| **SyncService / AnsibleRunner** | Mesmos serviços de antes, mas agora recebem **o caminho absoluto do playbook dinâmico** recém-gerado (em vez do nome hardcoded `default_profile`). |
| **ToolResolverAgent (Mini Agent / LLM + RAG)** | Recebe o nome bruto digitado pelo usuário ("Python 3.11") → **RAG (busca em tempo real de 2 fontes web: Chocolatey + DuckDuckGo)** → injeta resultados no prompt → LLM monta até 5 candidatos (pacote choco, MSI, ZIP, etc) APENAS com package_ids e URLs reais da busca → testa cada um no sandbox → salva o vencedor no SQLite. |
| **Camada RAG — Retrieval-Augmented Generation** | Executada SOMENTE se a ferramenta NÃO cair no fastpath `known_tools` (catálogo de 37 hardcoded). Fonte 1: scrape da página `https://community.chocolatey.org/packages?q=<QUERY>` (cards `.package-listing` com package_id/version/title/summary). Fonte 2: scrape `https://html.duckduckgo.com/html/?q=<QUERY>` (resolução do campo `?uddg=` de redirect para extrair URLs reais de download). NÃO levantam exception; erros ficam em `.errors` e LLM continua sem contexto. |
| **Máquina Alvo (Windows)** | Recebe as tasks do playbook dinâmico via Ansible/SSH PowerShell e instala cada ferramenta na ordem do usuário. |

---

# Requisitos Funcionais (OBRIGATÓRIOS)

## RF-001 · Acesso universal à tela de Configurações
Qualquer usuário autenticado (mesmo não administrador) consegue acessar `/settings` e gerenciar SEU playbook pessoal. O banner "Área reservada ao administrador" não aparece.

## RF-002 · Adicionar ferramenta só pelo nome (fluxo principal)
Na página de Configurações existe um único input de texto. O usuário digita um nome de software (ex: "Python 3.11", "VS Code", "Chrome", "Docker"), aperta Enter ou clica em **Adicionar ferramenta**. O sistema:
1. Valida que não existe duplicata de slug para o usuário (409 se existir).
2. Cria uma entrada no SQLite marcada como `resolving=1`.
3. Dispara o **ToolResolverAgent (Mini Agent)** em thread background.
4. Retorna HTTP 202 Accepted para o frontend.
5. O frontend faz polling a cada 2s até `resolving=0`, ou timeout em 20s.
6. Ao finalizar, a ferramenta aparece completa na lista com: nome, versão, método de instalação, pacote/URL, paths, variáveis de ambiente.

## RF-003 · Cadastro manual também existe
Se o Mini Agent falhar ou o usuário quiser editar algo manualmente, ele pode clicar em **Editar** em qualquer ferramenta e preencher diretamente: método, pacote, download_url, install_path, binary_path, env_vars[], etc. O UPDATE parcial é suportado.

## RF-004 · Ordem de execução personalizada (reordenar)
O usuário consegue mudar a ordem em que as ferramentas são instaladas. Operações:
- Setas ↑↓ em cada item (UI).
- Endpoint `POST /reorder` em lote, que valida:
  - Nenhum gap, 0 → N-1.
  - A ferramenta `fixed=1` (Chocolatey) **nunca** sai da ordem 0. Se o front passar o Chocolatey em outra posição, a API retorna 400 e não executa a transação.

## RF-005 · Ativar / Desativar (Switch)
Cada ferramenta tem um Switch. Se `enabled=0`:
- Ela **não aparece** no YAML gerado do playbook.
- **NÃO significa desinstalação**. Apenas "não instale mais essa em futuras sincronizações". (Conforme decisão do projeto: remover ferramenta não dispara desinstalação automática.)

## RF-006 · Remover ferramenta
Usuário clica em Remover. API valida:
- Se `fixed=1` (Chocolatey) → bloquear com 403 "Ferramenta fixa não pode ser removida".
- Senão → DELETE com sucesso 204.

## RF-007 · Ferramenta fixa (Chocolatey, ordem 0, obrigatória)
- Criada automaticamente como seed para todo usuário novo (na primeira vez que ele tem 0 tools).
- Bloqueada em UI e API: Switch DESABILITADO, Remove DESABILITADO, Reordenar DESABILITADO.
- **Sincronia aborta com 400** se por qualquer motivo o Chocolatey estiver `enabled=0`.

## RF-008 · Playbook gerado DINAMICAMENTE a cada sincronia
Antes de chamar o Ansible, o `SyncService`:
1. Lê as ferramentas `enabled=1` do user_id que disparou a sync.
2. Ordena por `order ASC`.
3. Valida se a lista não está vazia e se Chocolatey é a primeira.
4. Invoca o `DynamicPlaybookGenerator` que gera um arquivo novo em `SYNCLAB_PLAYBOOKS_DIR` com timestamp.
5. Passa **esse arquivo** para o AnsibleRunner rodar (não mais `default_profile`).

## RF-009 · Tasks por método de instalação + validação por caminho completo
Cada ferramenta no YAML dinâmico gera tasks específicas para seu método (`chocolatey`, `zip`, `msi`, `exe`), e SEMPRE uma task final rodando `"{{ binary_path }}" --version` via caminho físico completo, para evitar falsos negativos por PATH desatualizado no shell do Ansible. (Regra herdada do Java 19 no projeto.)

## RF-010 · Fallbacks múltiplos do Mini Agent
Quando o usuário adiciona uma ferramenta via nome, o **ToolResolverAgent NÃO devolve só 1 candidato**: ele gera **5 candidatos ordenados por preferência** (1) Chocolatey → (2) MSI → (3) ZIP → (4) EXE → (5) Script) e testa cada um no sandbox (HEAD/GET em URLs, checagem de sintaxe de YAML) até encontrar o primeiro que funciona. Se NENHUM funcionar, a ferramenta é salva com `enabled=0` e description pedindo edição manual.

## RF-014 · Camada RAG (Retrieval-Augmented Generation) OBRIGATÓRIA antes do LLM
Para reduzir a taxa de "dummy-fallback" (~60% em ferramentas niche fora do catálogo), antes de chamar a LLM o agente **DEVE** executar uma etapa de busca de internet em tempo real e injetar os resultados NO PROMPT com instruções estritas. Regras:

1. **Fastpath skip obrigatório**: a etapa RAG **NÃO** é executada se a ferramenta for resolvida pelo catálogo `known_tools` (37 ferramentas hardcoded — Git, Python, Node, VSC, Ruby, Java, Blender, etc.). Condição: `if len(fastpath_candidates) == 0: run RAG`.
2. **2 fontes de busca obrigatórias**:
   - **Fonte #1 — Chocolatey Community (scrape HTML)**: `GET https://community.chocolatey.org/packages?q=<QUERY>&sortOrder=relevance`. Parse por cards `<li class="package-listing"` extraindo `data-package-id`, `data-package-version`, `.package-listing-title`, `.package-listing-description`. Top 10 matches.
   - **Fonte #2 — DuckDuckGo search (scrape HTML)**: `GET https://html.duckduckgo.com/html/?q=<QUERY+windows+download+x64+.exe+.msi+.zip+portable>`. Parse por `<a class="result__a"` + `<a class="result__url"`, resolver URL real via campo de redirect `?uddg=<URL_ENCODED>` (parâmetro DDG). Top 5 URLs.
3. **Prompt injection obrigatória**: montar seção `── RESULTADOS DA PESQUISA EM TEMPO REAL (RAG) ──` com 2 blocos:
   - `PACOTES CHOCOLATEY ENCONTRADOS (package_id / version / title / summary)` com rank 1..N
   - `DOWNLOADS DIRETOS ENCONTRADOS NA WEB (URL / title / snippet)` com rank 1..N
   E adicionar **regras explícitas**:
   - `Package_name SÓ pode ser UM DOS package_id ABAIXO. NÃO invente!`
   - `download_url SÓ pode ser UM DOS URLs acima. Não invente!`
4. **Graceful degradation**: NÃO levantarem exception de rede ou de parse. Qualquer erro de busca vira entrada em `.errors` amigável do `RagContext`; o prompt terá a seção RAG vazia "Nenhum resultado encontrado" e a LLM continua (taxa dummy volta, mas o Mini Agent NÃO quebra).
5. **Sanitização obrigatória de todos os campos do RAG**: title ≤140 chars, summary/snippet ≤200 chars, remover HTML entities (`html.unescape`), remover espaços múltiplos, URLs sempre absolutas http/https.

## RF-011 · Variáveis de ambiente e PATH
Uma ferramenta pode ter múltiplas `env_vars[]` (ex: `JAVA_HOME`). Cada var tem:
- `name` (ex: `JAVA_HOME`)
- `value` (ex: `C:\Java\jdk-19.0.2`)
- `scope` = `Machine` / `User`
- `add_to_path` = true/false → se true, o `value` (ou `value + \bin`) também é adicionado ao PATH de escopo correspondente.

## RF-012 · Preview YAML (opcional mas útil)
Existe um endpoint `/preview-yaml` (sem side effects) que gera o playbook em memória e retorna a string do YAML para o usuário conferir antes de sincronizar.

## RF-013 · Reset de playbook para padrão
`POST /reset-defaults` apaga tudo do usuário que não é fixed e reinsere seed (Chocolatey + Java 19). Útil para recuperar estado.

---

# Critérios de Aceite

## CA-001
A tela `/settings` abre para **qualquer usuário autenticado** sem erro. Não há banner de "Área de administrador". Não há seção de Usuários recentes, nem card de Usuários, nem sincronia em massa.

## CA-002
Usuário digita "Python 3.11" + Enter. A ferramenta aparece imediatamente na lista com um spinner de "Resolvendo". No máximo 20 segundos depois, ela passa a ter method definido, package_name (ou download_url), binary_path, e status resolvido.

## CA-003
Se o usuário adicionar a mesma ferramenta duas vezes → 409 Conflict e toast de aviso.

## CA-004
Se o usuário clicar em **Remover** no Chocolatey → 403 Forbidden. Se ele tentar desativar via Switch → UI desabilita; se API receber PATCH `enabled=false` → 400/403. Se tentar reordenar para posição 2 → 400 no reorder.

## CA-005
Usuário cria um playbook com: [0] Chocolatey (fixo), [1] Git, [2] Python 3.11, [3] Node.js. Depois desativa o Git. Vai na tela de Sincronia e dispara a sincronia da máquina. No final, a máquina tem **choco.exe + python.exe + node.exe** e NÃO tem git.exe (pois foi desativado).

## CA-006
O arquivo gerado dinamicamente no disco (`user_*_machine_*_*.yml`) não tem caracteres de controle como `\b BACKSPACE` e passa `ansible-playbook --syntax-check` sem erros.

## CA-007
A sincronia funciona sem nenhuma chamada para o LLM. O Mini Agent só foi chamado na etapa de criar as ferramentas. O hot path da sync usa apenas os dados persistidos no SQLite.

## CA-008
Se o Mini Agent tentar adicionar "FerramentaInexistente123" e NENHUM dos 5 candidatos passar no sandbox → a ferramenta fica `enabled=0` no banco, e a UI mostra um aviso "Não foi possível resolver automaticamente. Edite manualmente." ao lado.

## CA-009
Após uma sincronia com falha (ex: Python 3.11 MSI veio com URL quebrada e a task da ferramenta falhou), o `diagnostico` final do sync_job contém `falha_ferramenta=Python 3.11 metodo=msi`.

## CA-010 (RAG) — Fastpath NÃO chama busca de internet
Usuário digita "Python 3.11", "Git", "Node.js", "VS Code", "Java 19", "Ruby 3.2", "Blender 4.2" ou qualquer outra das **37 ferramentas do catálogo `known_tools` hardcoded**. O Mini Agent **NÃO gasta NENHUMA requisição de rede** (nem de busca web, nem LLM): cai direto no fastpath, método = known_tools, tempo de resolução < 200ms.

## CA-011 (RAG) — Ferramenta niche CHAMA busca de internet e injeta no prompt
Usuário digita "Houdini FX 19", "ZBrush 2025", "Altium Designer 24", "PostgreSQL 16" ou outra fora do catálogo. O Mini Agent executa o fluxo exato:
1. Fastpath = None → chama RAG.
2. Fonte Chocolatey retorna package_ids reais (ex.: `sidefx-houdini`, `postgresql`, `altium-designer`).
3. Fonte DuckDuckGo retorna URLs reais de páginas oficiais (ex.: `sidefx.com/downloads`, `postgresql.org/download/windows`, `altium.com/products/downloads`).
4. O prompt enviado para a LLM contém **literalmente os package_ids e URLs das buscas** e as regras "SÓ pode ser UM DOS abaixo".
5. O LLM usa package_name = algum id da lista choco e download_url = algum URL da lista DDG. **Não há invenção "dummy.exe C:\dummy"**.
6. `description` da ferramenta resolvida informa `via llm (com dados RAG)`.

## CA-012 (RAG) — Degradação graciosa se a internet do backend cair
Simular falta de rede (desligar Wi-Fi do container / offline). Usuário digita "FerramentaXYZ123ForaCatalogo". O Mini Agent:
1. RAG retorna 0 hits + 2 `.errors` (Choco: "connection error", DDG: "connection error").
2. Prompt continua com a seção "Nenhum resultado encontrado" → LLM tenta heurística.
3. NÃO há crash / HTTP 500 / loop infinito de `resolving=true`; a ferramenta tem status resolvida em <25s (ou pede edição manual).

---

# Fora do Escopo

- ❌ Desinstalação automática de ferramentas desativadas (elas só deixam de ser instaladas em futuros syncs; decisão do projeto).
- ❌ Múltiplos playbooks por usuário (MVP tem apenas 1 playbook por usuário).
- ❌ Agendamento / recorrência.
- ❌ Gerenciadores alternativos: Winget, Scoop (só Chocolatey + ZIP/MSI/EXE direto).
- ❌ Perfil de grupo / playbooks compartilhados entre usuários do laboratório (cada usuário tem o seu).
- ❌ Drag and drop para reordenação (MVP usa setas ↑↓ + endpoint em lote).
- ❌ Sandbox Windows real para testar os 5 candidatos do Mini Agent (MVP testa no mínimo com HEAD nas URLs + validação heurística).

---

# Regras de Negócio Resumidas

1. **Chocolatey é sagrado**: fixed=1, ordem=0, obrigatório, sempre ativado.
2. **Tudo por usuário**: rows no `playbook_tools` tem `user_id`; usuários não veem/edita tools uns dos outros.
3. **Persistência primeiro, LLM depois**: Mini Agent salva tudo no SQLite; durante sincronia, lemos apenas SQLite.
4. **RAG primeiro, LLM depois**: Para ferramentas fora do catálogo hardcoded, o agente SEMPRE consulta fontes reais de internet ANTES de gerar candidatos no LLM. A LLM nunca trabalha "no escuro". Nenhuma invenção de package_name ou URLs sem fonte.
5. **Sem LLM no hot path**: performance e disponibilidade > comodidade.
6. **Desativar ≠ desinstalar**: decision do projeto.
7. **Validação final por caminho completo**: nunca confiar no PATH do processo Ansible.
8. **Duplicatas bloqueadas**: unique (user_id, name slug).
