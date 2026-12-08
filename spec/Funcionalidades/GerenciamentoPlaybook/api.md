# API — Gerenciamento Dinâmico de Playbook

Arquivos novos: `vm-connect-api/app/playbook_tools/router.py` e `vm-connect-api/app/playbook_tools/schemas.py`.
Registrar em `app/main.py`:
```python
from app.playbook_tools.router import router as playbook_tools_router
app.include_router(playbook_tools_router, prefix="/api/v1/playbook", tags=["Playbook Dinâmico"])
```

---

## Autenticação — OBRIGATÓRIO em TODAS as rotas

Todas as rotas abaixo usam `Depends(require_authenticated_user)` → `current_user: models.UserSession`. Todas as operações são **escopadas por `current_user.id`**: um usuário nunca vê/edita/remove as ferramentas de outro.

Se não autenticado → `401 Unauthorized`.
Se tool_id não pertence ao usuário → `403 Forbidden` (nunca confirma nem nega a existência da ID, por segurança retorne 404, mas o where `user_id=X AND id=Y` já retorna None = 404 automaticamente).

---

# Schemas (Pydantic)

## Enums

```python
class InstallMethod(str, Enum):
    CHOCOLATEY = "chocolatey"
    ZIP = "zip"
    MSI = "msi"
    EXE = "exe"

class EnvVarScope(str, Enum):
    MACHINE = "Machine"
    USER = "User"
```

## EnvVar

```python
class PlaybookEnvVarBase(BaseModel):
    name: str                         # ex: "JAVA_HOME"
    value: str                        # ex: "C:\Java\jdk-19.0.2"
    scope: EnvVarScope = EnvVarScope.MACHINE
    add_to_path: bool = False         # Se True → também adiciona value\bin ao PATH

class PlaybookEnvVarCreate(PlaybookEnvVarBase):
    pass

class PlaybookEnvVarUpdate(PlaybookEnvVarBase):
    pass

class PlaybookEnvVarResponse(PlaybookEnvVarBase):
    id: str
    tool_id: str
    created_at: datetime
```

## Ferramenta

```python
class PlaybookToolBase(BaseModel):
    name: str                                 # slug: "python311"
    display_name: str                         # "Python 3.11"
    install_method: InstallMethod
    binary_path: str                          # SEMPRE obrigatório (validação final)
    description: Optional[str] = None
    version: Optional[str] = None
    package_name: Optional[str] = None        # só para chocolatey / msi com package
    download_url: Optional[str] = None        # só para zip / msi / exe
    install_path: Optional[str] = None        # pasta de instalação
    enabled: bool = True
    env_vars: List[PlaybookEnvVarCreate] = []

    # Validação cross-field (via @model_validator / root_validator)
    @model_validator(mode="after")
    def check_required_fields_per_method(self):
        if self.install_method == InstallMethod.CHOCOLATEY:
            if not self.package_name:
                raise ValueError("package_name é obrigatório quando install_method=chocolatey")
        if self.install_method in (InstallMethod.ZIP, InstallMethod.MSI, InstallMethod.EXE):
            if not self.download_url:
                raise ValueError("download_url é obrigatório quando install_method=zip/msi/exe")
            if not self.install_path:
                raise ValueError("install_path é obrigatório quando install_method=zip/msi/exe")
        if not self.binary_path:
            raise ValueError("binary_path é sempre obrigatório")
        return self

class PlaybookToolCreate(PlaybookToolBase):
    """Criação MANUAL do usuário (todos os campos preenchidos no modal)."""
    order: Optional[int] = None               # se None, usa max(order)+1 do usuário
    fixed: bool = False                       # bloqueia no backend se True e não é chocolatey

class PlaybookToolResolveRequest(BaseModel):
    """Solicita ao Mini Agent resolver um nome bruto digitado."""
    raw_input: str                            # ex: "Python 3.11"
    user_hints: List[str] = []                # ex: ["prefere_chocolatey", "nao_use_zip"]

class PlaybookToolUpdate(BaseModel):
    """Update PARCIAL. Todos os campos opcionais. Campos None não atualizados."""
    display_name: Optional[str] = None
    description: Optional[str] = None
    version: Optional[str] = None
    install_method: Optional[InstallMethod] = None
    package_name: Optional[str] = None
    download_url: Optional[str] = None
    install_path: Optional[str] = None
    binary_path: Optional[str] = None
    enabled: Optional[bool] = None
    env_vars: Optional[List[PlaybookEnvVarUpdate]] = None   # se vier uma lista, faz DELETE + INSERT de todas as vars

class PlaybookToolReorderItem(BaseModel):
    tool_id: str
    new_order: int

class PlaybookToolReorderRequest(BaseModel):
    items: List[PlaybookToolReorderItem]

class PlaybookToolResponse(PlaybookToolBase):
    id: str
    user_id: int
    order: int
    fixed: bool
    resolving: bool
    sandbox_attempts: int
    last_resolved_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime
    env_vars: List[PlaybookEnvVarResponse] = []

class PlaybookToolListResponse(BaseModel):
    tools: List[PlaybookToolResponse]
    total: int
    enabled: int
    fixed: int
    order_range_min: int
    order_range_max: int

class PlaybookYamlPreviewResponse(BaseModel):
    playbook_yaml: str                        # string completa do YAML
    total_tasks: int                          # quantidade de tasks Ansible geradas
    tools_included: List[PlaybookToolResponse]
    tools_excluded_disabled: List[str]        # display names de ferramentas desativadas
    warnings: List[str]                       # ex: "Aviso: faltou definir PATH para Node"
```

---

# Rotas

| # | Método | Rota | Código | O que faz | Request Body | Response Body |
|---|---|---|---|---|---|---|
| 1 | `GET` | `/api/v1/playbook/tools` | 200 OK | Lista todas as ferramentas do usuário, order ASC, com env_vars aninhadas. | — | `PlaybookToolListResponse` |
| 2 | `POST` | `/api/v1/playbook/tools` | 201 Created | Criação MANUAL (modal de edição). Todos os campos obrigatórios já validados por Pydantic. | `PlaybookToolCreate` | `PlaybookToolResponse` |
| 3 | `POST` | `/api/v1/playbook/tools/resolve` | 202 Accepted | **Fluxo principal**: usuário digitou nome bruto → Mini Agent resolve em background. Retorna a ferramenta parcial (resolving=True). | `PlaybookToolResolveRequest` | `PlaybookToolResponse` parcial |
| 4 | `POST` | `/api/v1/playbook/tools/{tool_id}/resolve` | 202 Accepted | Re-disparar Mini Agent para uma tool existente. Incrementa `sandbox_attempts`. | — | `PlaybookToolResponse` |
| 5 | `PATCH` | `/api/v1/playbook/tools/{tool_id}` | 200 OK | Update PARCIAL. Campos None são ignorados. Se veio `env_vars` → delete + insert lote. | `PlaybookToolUpdate` | `PlaybookToolResponse` |
| 6 | `DELETE` | `/api/v1/playbook/tools/{tool_id}` | 204 No Content | Remove a tool + suas env_vars (CASCADE). | — | Vazio / `{}` |
| 7 | `POST` | `/api/v1/playbook/tools/reorder` | 200 OK | Atualiza ordem de TODAS as ferramentas em lote transacional. | `PlaybookToolReorderRequest` | `PlaybookToolListResponse` |
| 8 | `POST` | `/api/v1/playbook/tools/preview-yaml` | 200 OK | **Não persiste nada**. Gera em memória o playbook que seria rodado. Útil para UI "Visualizar YAML". | — | `PlaybookYamlPreviewResponse` |
| 9 | `POST` | `/api/v1/playbook/tools/reset-defaults` | 200 OK | DELETE todas as tools `fixed=0` do user + re-insere Chocolatey + Java 19. | — | `PlaybookToolListResponse` |

---

## Detalhes de cada rota

### 1. GET /api/v1/playbook/tools
```python
@router.get("/tools", response_model=PlaybookToolListResponse, status_code=200)
def list_tools(current_user=Depends(require_authenticated_user), repo=Depends(get_playbook_repo)):
    tools = repo.list_tools(current_user.id, enabled_only=False)
    return PlaybookToolListResponse(
        tools=tools,
        total=len(tools),
        enabled=sum(1 for t in tools if t.enabled),
        fixed=sum(1 for t in tools if t.fixed),
        order_range_min=min((t.order for t in tools), default=0),
        order_range_max=max((t.order for t in tools), default=0),
    )
```

### 2. POST /api/v1/playbook/tools (criação manual)
```python
@router.post("/tools", response_model=PlaybookToolResponse, status_code=201)
def create_tool_manual(body: PlaybookToolCreate, current_user=..., repo=...):
    if body.fixed and body.name != "chocolatey":
        raise HTTPException(400, "Apenas o Chocolatey pode ser fixed=True.")
    try:
        return repo.create_tool(current_user.id, body)
    except UniqueConstraintFailed:  # (user_id, name)
        raise HTTPException(409, f"Ferramenta '{body.name}' já existe no seu playbook.")
```

### 3. POST /api/v1/playbook/tools/resolve (Mini Agent)
```python
@router.post("/tools/resolve", response_model=PlaybookToolResponse, status_code=202)
def resolve_tool(body: PlaybookToolResolveRequest, current_user=..., repo=..., resolver=Depends(get_resolver_agent)):
    raw = body.raw_input.strip()
    if not raw:
        raise HTTPException(400, "raw_input não pode ser vazio.")
    slug = slugify(raw)
    if repo.has_tool_with_slug(current_user.id, slug):
        raise HTTPException(409, f"A ferramenta '{raw}' já existe no seu playbook (slug={slug}).")

    # Cria a row imediatamente, marcando como "resolvendo"
    pending_tool = repo.create_pending_resolve_tool(
        user_id=current_user.id,
        raw_input=raw,
        slug=slug,
    )

    # Dispara Mini Agent em thread background (não espera)
    threading.Thread(
        target=resolver.resolve_and_save,
        args=(pending_tool.id, current_user.id, raw, body.user_hints),
        daemon=True,
    ).start()

    return pending_tool
```

### 4. POST /api/v1/playbook/tools/{tool_id}/resolve (re-solicitar)
- Bloqueia se `fixed=1` (Chocolatey não precisa ser resolvido novamente).
- Mesmo comportamento: `resolving=1`, nova thread background, incrementa `sandbox_attempts` ao final.

### 5. PATCH /api/v1/playbook/tools/{tool_id}
**Validações de fixed**: se a tool tem `fixed=1`:
- Pode atualizar apenas: `description`, `version`, `binary_path`, `env_vars[]`.
- **Bloqueia** com 403 se tentar alterar: `enabled=False`, `install_method`, `package_name` → download_url, `name`, `order`.

Atualiza `updated_at = datetime.utcnow()`.

### 6. DELETE /api/v1/playbook/tools/{tool_id}
```python
if tool.fixed:
    raise HTTPException(403, detail=(
        "Ferramenta fixa (Chocolatey) não pode ser removida. "
        "Ela é pré-requisito de todas as outras instalações."
    ))
```

### 7. POST /api/v1/playbook/tools/reorder
Validações em ordem:
1. `len(items) == total_tools_do_usuario` → senão 400 "Informe todas as ferramentas para reordenar."
2. Todos os `tool_id` em items pertencem ao user.
3. `[it.new_order for it in items]` é exatamente `list(range(total))` → sem gaps, sem duplicatas.
4. A tool `fixed=1` (Chocolatey) tem `new_order == 0` em items; se não → 400 "Chocolatey (ferramenta fixa) deve permanecer em ordem=0".

Roda UPDATE em 1 transação. Retorna lista final.

### 8. POST /api/v1/playbook/tools/preview-yaml
- Lê `enabled_only=True` do usuário, ordena.
- Valida se lista vazia → 400 "Nenhuma ferramenta ativada."
- Valida se a primeira não é Chocolatey → 400 "Playbook inválido: precisa do Chocolatey (ordem 0) ativado."
- Invoca `DynamicPlaybookGenerator.render_yaml(tools)` → string. **Não escreve em disco**.
- Conta tasks (parse do YAML ou heuristicamente: cada método gera X tasks).
- Retorna 200.

### 9. POST /api/v1/playbook/tools/reset-defaults
- `repo.reset_to_defaults(user_id)`
- Retorna `PlaybookToolListResponse`.

---

# Tratamento de Erros (exemplos)

| Situação | HTTP Code | Mensagem |
|---|---|---|
| Sem autenticação | 401 | `{"detail":"Sessão expirada ou inválida."}` |
| tool_id não existe ou não pertence ao usuário | 404 | `{"detail":"Ferramenta não encontrada."}` |
| Slug duplicado (criar) | 409 | `{"detail":"Ferramenta 'python311' já está no seu playbook."}` |
| Reorder com Chocolatey em ordem != 0 | 400 | `{"detail":"Chocolatey (fixa) deve permanecer na primeira posição (order=0)."}` |
| Reorder com gaps ou items incompletos | 400 | `{"detail":"A lista de reordenação está incompleta ou tem posições duplicadas/gaps."}` |
| Tentar remover/desativar Chocolatey | 403 | `{"detail":"Ferramenta fixa (Chocolatey) não pode ser removida ou desativada. É pré-requisito."}` |
| PATCH alterando campo proibido em fixed | 403 | `{"detail":"Campo 'install_method' não pode ser alterado em ferramentas fixas."}` |
| Preview-yaml sem ferramentas habilitadas | 400 | `{"detail":"Ative pelo menos o Chocolatey antes de gerar o playbook."}` |
| Resolve com LLM timeout (depois de terminar a thread) | A ferramenta fica `enabled=0` + description com mensagem: *"Não foi possível resolver automaticamente após X tentativas no sandbox. Edite a ferramenta manualmente."* | 200 no polling, mas UI tem que mostrar aviso |

---

# Convenções de Response Body

- Erros sempre usam `detail: str` (padrão FastAPI / Starlette).
- Todas as datas são ISO-8601 strings UTC, parseadas via Pydantic `datetime`.
- `PlaybookToolResponse` SEMPRE inclui as `env_vars[]` aninhadas (não é necessário um endpoint separado para listar vars).
- O Frontend **nunca calcula ordem localmente**. Sempre confia na resposta da API.
