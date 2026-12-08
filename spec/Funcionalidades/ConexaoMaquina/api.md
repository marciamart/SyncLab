# API - Conexão entre Máquina e Servidor (100% fiel ao código real)

## Objetivo

Disponibilizar os endpoints responsáveis pela comunicação entre as máquinas do laboratório (cliente Windows → API do SyncLab.

Esta API atua como ponto central de registro, identificação, heartbeat e atualização do inventário utilizado pelo Ansible. Toda comunicação realizada pelo Bootstrap (`SyncLab-Setup.ps1`), pelo Heartbeat (Scheduled Task) e pelo painel (frontend) passa exclusivamente por estes endpoints.

> ⚠️ **Prefixo global:** todos os routers reais usam `APIRouter(prefix="/api/v1/...")`. Nenhum endpoint de conexão/máquina/bootstrap existe sem `/api/v1` no começo.

---

# Responsabilidades (Confirmadas no Código)

A API é responsável por:

- Registrar novas máquinas (`POST /api/v1/machines/register`) — **SEM autenticação, pois o cliente Windows não tem credencial inicial.
- Gerar ou recuperar (upsert) Machine UUID.
- Atualizar informações via Heartbeat (`POST /api/v1/machines/heartbeat`) — **SEM autenticação.**
- Disponibilizar a chave pública Ed25519 do servidor.
- Informar status resumido da máquina (`/{uuid}/status`) — **SEM autenticação** (onboarding polling).**
- Disponibilizar consulta completa da máquina (`/{uuid}`) e lista — **COM autenticação Bearer.**
- Validar formatos de entrada (UUID, IP, MAC, OS, SIAPE) via Pydantic.

A API **não** executa Playbooks Ansible durante registro ou heartbeats. A sincronização fica no módulo `/api/v1/sync`.

---

# Prefixos por Router (Real)

| Router | Prefixo HTTP |
|--------|-------------|
| machines.router | `/api/v1/machines` |
| bootstrap.router | `/api/v1/bootstrap` |

---

# Endpoint 1 — Registro da Máquina

```
POST /api/v1/machines/register
Autenticação: NÃO EXIGE (Bootstrap roda sem credencial)
Status de resposta: 201 Created
```

### Objetivo

Cadastra uma máquina na plataforma (ou recupera/atualiza uma existente via **upsert inteligente** usando UUID ou MAC).

---

### Request

Campos `MachineRegisterRequest` (Pydantic — [schemas.py L134-L175](file:///c:/Users/M%C3%A1rcia%20Martins/OneDrive/Desktop/UFC/TCC/projeto/vm-connect-api/app/schemas.py#L134-L175)):

```json
{
    "hostname": "LAB-PC-01",
    "ip": "192.168.0.21",
    "mac": "AA:BB:CC:DD:EE:FF",
    "os": "Windows 11 Pro",
    "version": "23H2",
    "machine_uuid": null
}
```

> ⚠️ **Exemplo de MAC ANTIGO era INVÁLIDO:** `"AA-BB-CC-DD"` só tem 4 pares. O MAC precisa de **6 pares hexadecimais** separados por `:` ou `-`. O validador Pydantic normaliza para `:` e MAIÚSCULAS.

Campo `machine_uuid` — **OPCIONAL** (chave do upsert):
- **Se PREENCHIDO (lido de `C:\ProgramData\SyncLab\machine.json`) → tenta match por UUID primeiro.
- **Se NULL** → tenta match por `mac_address`.
- **Se nenhum match** → cria UUID v4 NOVO.

---

### Processamento Real (service.py `register()`)

1. Valida Pydantic (IP, MAC, OS, hostname, UUID se fornecido).
2. Upsert:
   a. Tem `machine_uuid` no body? → `SELECT * FROM machines WHERE machine_uuid = ?`. Encontrou? → UPDATE + retorna mesmo UUID.
   b. Não? → `SELECT * FROM machines WHERE mac_address = ?`. Encontrou? → UPDATE + retorna UUID existente.
   c. Nada? → `INSERT` com **novo UUID** gerado pela API.
3. Retorna `{ machine_uuid }`.

---

### Response

```json
{
    "machine_uuid": "550e8400-e29b-41d4-a716-446655440000"
}
```

---

# Endpoint 2 — Heartbeat

```
POST /api/v1/machines/heartbeat
Autenticação: NÃO EXIGE (Scheduled Task executa como SYSTEM, não tem senha)
Status resposta: 200 OK
```

### Objetivo

Atualiza informações vivas da máquina e confirma "a máquina está ligada e se comunicando com a API". Após **1 heartbeat bem-sucedido**, a máquina fica `ansible_ready = 1` e `bootstrap_completed = 1`.

---

### Request

`MachineHeartbeatRequest` — campos todos obrigatórios exceto `timestamp`:

```json
{
    "machine_uuid": "550e8400-e29b-41d4-a716-446655440000",
    "hostname": "LAB-PC-01",
    "ip": "192.168.0.35",
    "mac": "AA:BB:CC:DD:EE:FF",
    "os": "Windows 11 Pro",
    "version": "23H2",
    "timestamp": "2026-08-11T09:12:00"
}
```

---

### Processamento (service.py `heartbeat()`)

1. Valida UUID existe → 404 se não encontrar.
2. **UPDATE SQL:**
```sql
UPDATE machines SET
  hostname = ?, ip = ?, mac_address = ?, operating_system = ?, os_version = ?,
  last_seen = ?, ansible_ready = 1, bootstrap_completed = 1, updated_at = ?
WHERE machine_uuid = ?
```
3. Retorna `{ "status": "online" }`.

> 💡 Mudanças de IP (DHCP) **não geram nova linha na tabela**, só sobrescrevem o campo.

---

### Response

```json
{
    "status": "online"
}
```

---

# Endpoint 3 — Download da Chave Pública

```
GET /api/v1/bootstrap/public-key
Query opcional: ?format=text OU ?format=json (padrão = json)
Autenticação: NÃO EXIGE
```

### Objetivo

Disponibiliza a chave pública Ed25519 do servidor. O Bootstrap copia esta chave para `C:\ProgramData\ssh\administrators_authorized_keys` com ACL SYSTEM + Administradores.

---

### Response

**Se `?format=text`** (retorna `Content-Type: text/plain`):

```
ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIF... synclab-server
```

**Se default (JSON — `PublicKeyResponse`):

```json
{
  "public_key": "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAA...",
  "comment": "synclab-server",
  "generated_at": "2026-08-11T09:00:00"
}
```

---

# Endpoint 4 — Consulta de Status (RESUMIDO, Onboarding)

```
GET /api/v1/machines/{machine_uuid}/status
Autenticação: NÃO EXIGE (usado durante onboarding / frontend polling)
Status resposta: 200 OK
```

### Objetivo

Endpoint **leve** para o frontend ficar verificando "a máquina já apareceu no banco / já está pronta para Ansible".

> ⚠️ **ANTIGO spec ERRADO:** Este endpoint NÃO retornava `MachineResponse` completo. Ele retorna `MachineStatusResponse` só com 3 campos:**

### Response (`MachineStatusResponse`):

```json
{
    "registered": true,
    "ansible_ready": true,
    "last_seen": "2026-08-11T09:15:00"
}
```

- `registered`: se a machine_uuid existe na tabela machines.
- `ansible_ready`: campo booleano (convertido de INTEGER 0/1).**
- `last_seen`: último heartbeat ou NULL.

---

# Endpoint 5 — Consulta Completa da Máquina (Admin)

```
GET /api/v1/machines/{machine_uuid}
Autenticação: Bearer token OBRIGATÓRIO (Depends require_authenticated_user)
Status resposta: 200 OK
```

### Objetivo

Retorna **todos os campos da máquina (tudo em `MachineResponse`). Usado na tela de detalhe da máquina no painel admin.

### Response:
```json
{
  "id": 1,
  "machine_uuid": "550e8400...",
  "hostname": "LAB-PC-01",
  "ip": "192.168.0.35",
  "mac_address": "AA:BB:CC:DD:EE:FF",
  "operating_system": "Windows 11 Pro",
  "os_version": "23H2",
  "ansible_ready": true,
  "bootstrap_completed": true,
  "last_seen": "2026-08-11T09:15:00",
  "created_at": "...",
  "updated_at": "..."
}
```

---

# Endpoint 6 — Listar Todas as Máquinas

```
GET /api/v1/machines
Autenticação: Bearer OBRIGATÓRIO
Status resposta: 200 OK
```

Retorna lista JSON array de `MachineResponse` completo. MVP sem paginação (`limit/offset` não implementados no service.py.

---

# Outros Endpoints Relevantes para Conexão (no bootstrap.router)

Além dos 6 acima, o bootstrap router também disponibiliza (todos sob `/api/v1/bootstrap/...`):

### Onboarding Sessions

| Endpoint | Auth? | Descrição |
|----------|--------|-----------|
| `POST /api/v1/bootstrap/onboarding-sessions?ttl_minutes=30` | Bearer | Cria sessão pending (QR code demonstração TCC). |
| `GET /api/v1/bootstrap/onboarding-sessions/{session_id}` | Bearer | Consulta status da sessão. |
| `POST /api/v1/bootstrap/onboarding-sessions/{session_id}/complete` | NÃO | Bootstrap avisa conclusão (req body `{session_token, machine_uuid}`. |
| `POST /api/v1/bootstrap/onboarding-sessions/{session_id}/attach-machine` | Bearer | Linka sessão a uma máquina já registrada. |

### Download de Scripts (todos com interpolação de URL base)

| Endpoint | Auth? |
|----------|--------|
| `GET /api/v1/bootstrap/scripts/synclab-setup.ps1?api_base_url=...&session_id=...` | Bearer |
| `GET /api/v1/bootstrap/scripts/synclab-bootstrap.ps1?api_base_url=...` | Bearer |
| `GET /api/v1/bootstrap/scripts/synclab-heartbeat.ps1?api_base_url=...` | Bearer |

### Inventário

| Endpoint | Auth? | Descrição |
|----------|--------|-----------|
| `GET /api/v1/bootstrap/inventory` | Bearer | Consulta `InventoryFile` — só lê. |
| `POST /api/v1/bootstrap/inventory/refresh` | Bearer | Força `write_inventory()` do SQLite. |

---

# Validações (Pydantic em schemas.py)

Todas as validações são de **validadas no servidor antes de tocar o banco:

- **UUID:** `uuid.UUID(...)` Python padrão v4.
- **IP:** `ipaddress.IPv4Address` OU `IPv6Address`.
- **MAC:** regex `^([0-9A-F]{2}[:-]){5}([0-9A-F]{2}$` → normalizado para `:` e letras MAIÚSCULAS.
- **Sistema Operacional:** pelo menos um dos `windows/linux/macos` nome em lowercase tem que estar contido.
- **Hostname:** não pode ser string vazia.
- **SIAPE:** só dígitos, mínimo 3.
- **Senha:** mínimo 8 chars, sem whitespace.

---

# Persistência

Tudo em SQLite 3.30+ via `sqlite3` módulo Python **sem ORM.** A identificador canônico da máquina SEMPRE é `machine_uuid`.

- `machine_uuid` = TEXT UNIQUE` na tabela `machines`.
- `last_seen` é atualizado em TODO heartbeat (UPDATE).
- Heartbeat sempre UPDATE por UUID (nunca INSERT).)

---

# Segurança (CONFROLA)

### 🔒 Regra de autenticação POR ENDPOINT REAL:

| Endpoint | Exige autenticação? |
|----------|-------------------|
| `POST /api/v1/machines/register` | ❌ NÃO |
| `POST /api/v1/machines/heartbeat` | ❌ NÃO |
| `GET /api/v1/machines/{uuid}/status` | ❌ NÃO |
| `GET /api/v1/machines/{uuid}` | ✅ SIM Bearer |
| `GET /api/v1/machines` | ✅ SIM Bearer |
| `GET /api/v1/bootstrap/public-key` | ❌ NÃO |
| `POST /api/v1/bootstrap/onboarding-sessions` | ✅ SIM Bearer |
| `POST /api/v1/bootstrap/onboarding-sessions/.../complete` | ❌ NÃO |
| Demais bootstrap | ✅ SIM Bearer |

> ⚠️ **ANTIGO spec MENTIRA:** "Os endpoints deverão aceitar apenas requisições autenticadas." — ISSO É FALSO para os 4 endpoints acima. Bootstrap/Heartbeat/Register/Status rodam sem credencial, pois de outra forma a máquina Windows nunca conseguiria se cadastrar (chicken-and-egg problem).

Outros pontos segurança:
- **HTTPS recomendado em produção (MVP aceita HTTP no docker-compose local).
- **machine_uuid NÃO é mecanismo de autenticação — ele só identifica.
- **Onboarding** usa `session_token` longo e secreto como prova de conclusão como um "one-time password"

---

# Integração com o Ansible

Após um heartbeat válido, o **registro UPDATE as informações no SQLite.

> ⚠️ **ATENÇÃO:** O inventário Ansible **NÃO** é regenerado a CADA heartbeat automaticamente dentro do endpoint heartbeat(). Inventário é atualizado:
1. No startup do container.
2. Antes de cada sincronização (`/sync/start).
3. Quando admin chama `POST /sync/inventory/update ou `/bootstrap/inventory/refresh.

Nenhum playbook roda via registro ou heartbeat. A execução de playbooks continua exclusiva de ação do administrador em `/api/v1/sync/start`.
