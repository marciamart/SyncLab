# SyncLab · VM Connect (vm-connect)

Projeto monorepo da plataforma SyncLab, com backend em Python/FastAPI (SQLite) e frontend em React 19 + TanStack (Router e Query). Este README reúne o passo a passo **único** para subir ambos os projetos e validar os fluxos de **autenticação** e **conexão de máquinas virtuais à nuvem** (Bootstrap PowerShell + Heartbeat agendado + Inventário Ansible dinâmico).

> Para detalhes específicos da API, consulte também [vm-connect-api/README.md](file:///c:/Users/Márcia%20Martins/OneDrive/Desktop/UFC/TCC/projeto/vm-connect-api/README.md).

---

## 1. Estrutura do projeto

```text
projeto/
├── spec/
│   ├── AGENT.md                    (Definition of Done + regras do agente)
│   ├── Funcionalidades/
│   │   ├── Login.md
│   │   └── ConexaoMaquina/         (spec + tasks + docs auxiliares)
│   └── diario/
│       ├── 2026-07-28.md           (feature Login + CORS + README)
│       └── 2026-07-31.md           (feature ConexaoMaquina)
├── vm-connect-api/                 # Backend (FastAPI + SQLite)
│   ├── app/
│   │   ├── auth/                   (Login · repository/service/router/security)
│   │   ├── machines/               (Máquinas · register/heartbeat/status/CRUD)
│   │   ├── bootstrap/              (Chaves SSH Ed25519 + sessions temporárias + downloads de script)
│   │   └── sessions.py         (Repository + Service para onboarding automático)
│   ├── inventory/              (Gerador dinâmico de inventário Ansible)
│   ├── ansible/                (Executor placeholder de playbooks)
│   ├── ssh/                    (synclab_ed25519[.pub] gerado auto)
│   ├── ansible/
│   │   ├── inventory/          (inventory.yml gerado idempotentemente)
│   │   ├── playbooks/          (ping_all.yml default)
│   │   └── logs/               (logs estruturados por execução)
│   ├── database.py
│   ├── main.py
│   └── schemas.py
├── bootstrap-scripts/
│   ├── SyncLab-Setup.ps1       (Instalador único: OpenSSH + chave + registro + instala o agente)
│   └── SyncLab-Agent.ps1       (Agente permanente: heartbeat, auto-reparo das tarefas, re-registro)
├── tests/                      (54 testes passando)
│   ├── requirements.txt
│   ├── init_db.py
│   └── README.md
└── vm-connect-hub/                 # Frontend (React + Vite + TanStack)
    ├── src/
    │   ├── api/
    │   │   ├── auth.ts
    │   │   └── machines.ts         (Client + hooks com polling 5s/15s/30s)
    │   ├── hooks/useRouteGuard.ts
    │   ├── components/
    │   └── routes/
    │       ├── onboarding.tsx      (Download scripts + acompanhar registro)
    │       ├── dashboard.tsx       (Cards reais: Total / Online / Inventário)
    │       ├── admin.tsx           (Tabela de máquinas cadastradas)
    │       └── status.tsx          (Detalhes da máquina conectada)
    ├── package.json
    └── vite.config.ts
```

---

## 2. Pré-requisitos

Antes de rodar o projeto, instale:

- **Python 3.10+** (de preferência 3.10 ou 3.11, comprovados com `passlib[bcrypt]`).
- **Node.js 20.11+** ou **Bun 1.2+**.
- **PowerShell 5+** (Windows) ou qualquer shell compatível.

Verifique as versões:

```powershell
python --version
node --version
npm --version
```

---

## 3. Como rodar o projeto completo (2 terminais)

Abra **dois terminais PowerShell** no diretório raiz do projeto:
```
c:\Users\Márcia Martins\OneDrive\Desktop\UFC\TCC\projeto
```

### Terminal A — Backend (`vm-connect-api`)

```powershell
cd vm-connect-api

# Cria ambiente virtual (uma vez só)
python -m venv .venv

# Ativa o ambiente virtual
.\.venv\Scripts\Activate.ps1

# Instala dependências
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# Inicializa o banco SQLite (cria app/database/app.db com tabelas users, sessions, machines)
.\.venv\Scripts\python.exe init_db.py

# Sobe a API com hot reload
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Quando a API subir você verá:
- `INFO: Uvicorn running on http://127.0.0.1:8000`
- `api.started database=sqlite`

Endpoints úteis:
- Health check: `http://127.0.0.1:8000/health`
- Swagger/OpenAPI: `http://127.0.0.1:8000/docs`
- Autenticação: `http://127.0.0.1:8000/api/v1/auth/...`
- Máquinas (Bootstrap/Heartbeat): `http://127.0.0.1:8000/api/v1/machines/...`
- Bootstrap (Chave pública + scripts): `http://127.0.0.1:8000/api/v1/bootstrap/...`

#### Variáveis de ambiente (opcionais) do backend

```powershell
# Permitir origens CORS fixas (vírgula-separado)
$env:CORS_ALLOW_ORIGINS = "http://localhost:5173,https://meuapp.ufc.br"

# Permitir origens CORS via regex (padrão cobre localhost qualquer porta)
$env:CORS_ALLOW_ORIGIN_PATTERN = "^https?://.*\.ufc\.br$"
```

---

### Terminal B — Frontend (`vm-connect-hub`)

**Importante:** mantenha a API rodando no Terminal A antes de subir o frontend.

```powershell
cd vm-connect-hub

# Instala dependências npm (uma vez só)
npm.cmd install

# Aponta o frontend para a API local (use a mesma porta de Terminal A)
$env:VITE_API_BASE_URL = "http://127.0.0.1:8000"

# Sobe o Vite dev server
npm.cmd run dev
```

Normalmente o frontend sobe em `http://127.0.0.1:5173`. Abra essa URL no navegador.

> Se `VITE_API_BASE_URL` não for definido, o frontend assume `http://127.0.0.1:8000` por padrão. Para produção/homologação, sobrescreva essa variável.

---

## 4. Fluxo de validação rápida (3 min)

1. Abra `http://127.0.0.1:5173`
2. Vá na aba **Cadastrar** e preencha:
   - Nome completo: `Administrador Teste`
   - SIAPE: `112233`
   - Senha: `SenhaForte123`
   - Confirmar senha: `SenhaForte123`
3. Clique em **Criar conta**. Você deve voltar para a aba Entrar com SIAPE pré-preenchido.
4. Faça login com `112233` / `SenhaForte123`.
5. Resultado esperado:
   - Você é redirecionado para `/onboarding` ou `/dashboard`.
   - O cabeçalho superior mostra **Avatar · Administrador Teste · SIAPE 112233**.
   - Clicando no menu do avatar → **Sair**, a sessão é encerrada e você volta à tela de login.
   - Tentar acessar `/dashboard` sem login redireciona para `/`.

---

## 5. Conectar uma Máquina Windows à Nuvem (Onboarding Automático · 5 min)

Antes de começar: mantenha o backend **rodando** no Terminal A e o frontend **rodando** no Terminal B, e tenha feito login com um usuário criado (passo 4 acima).

### 5.1 Visão geral (NOVO fluxo sem colar UUID)

O onboarding de uma VM Windows para o SyncLab agora usa **um único script PowerShell** e **dispensa cópia manual de UUID**:
- `SyncLab-Setup.ps1` — arquivo único baixado já associado a uma **sessão temporária de onboarding** (30 minutos). O script configura OpenSSH, chave pública SSH, coleta inventário, registra a máquina, **grava o agente em `C:\ProgramData\SyncLab\SyncLab-Agent.ps1`** (recebido em base64 dentro do próprio download), manda o agente registrar as Scheduled Tasks SYSTEM e **notifica a API automaticamente** ao fim. O frontend faz polling da sessão e descobre o UUID sem intervenção manual.
- **Uma instalação basta.** Depois do Setup a máquina se mantém sozinha: ver a seção 5.5.
- Os endpoints antigos `synclab-bootstrap.ps1` e `synclab-heartbeat.ps1` seguem respondendo, mas como aliases (o primeiro entrega o Setup unificado, o segundo o agente). Os scripts separados foram removidos porque registravam a tarefa agendada com repetição limitada a 24h.

### 5.2 Passo a passo (frontend + VM Windows)

1. **No navegador (frontend):**
   - Faça login e acesse a rota `/onboarding`.
   - Clique no botão **Criar sessão e baixar setup**.
   - Aguarde ~2s: uma sessão temporária é criada no backend e o navegador baixa `SyncLab-Setup.ps1` **já interpolado** com `api_base_url`, `session_id` e `session_token`.

2. **Na VM Windows (alvo):**
   - Copie `SyncLab-Setup.ps1` para uma pasta como `C:\Temp\SyncLabSetup`.
   - Abra o **PowerShell como Administrador** (obrigatório).
   - (Opcional, uma vez por VM) Permita scripts:
     ```powershell
     Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope LocalMachine -Force
     ```
   - Execute o setup:
     ```powershell
     cd C:\Temp\SyncLabSetup
     .\SyncLab-Setup.ps1
     ```
   - Para reexecutar (ignorando idempotência):
     ```powershell
     .\SyncLab-Setup.ps1 -Force
     ```

### 5.3 O que o SyncLab-Setup.ps1 faz internamente (9 passos)

1. Valida execução como Administrador e resolve URL da API + credenciais da sessão.
2. **Idempotência:** se `C:\ProgramData\SyncLab\machine.json` já existir → `exit 0` (use `-Force` para sobrescrever).
3. Instala OpenSSH Server via `Add-WindowsCapability` com fallback para Windows Server.
4. Configura `sshd` como Automático + libera regra de firewall "SyncLab SSH" (TCP 22).
5. Baixa a chave pública Ed25519 do backend e grava em `C:\ProgramData\ssh\administrators_authorized_keys` (permissoes Administradores + SYSTEM: F).
6. Coleta Hostname / IP (filtra APIPA e loopback) / MAC / OS Caption + Version via WMI.
7. `POST /api/v1/machines/register` → recebe `machine_uuid`.
8. Salva `C:\ProgramData\SyncLab\machine.json` (inclui `onboarding_session_id`) + grava o `SyncLab-Agent.ps1` (validando a sintaxe antes) + chama `SyncLab-Agent.ps1 -Mode Install`, que registra as duas Scheduled Tasks e envia o primeiro heartbeat. O Setup então **confere o resultado real** (`Get-ScheduledTask`) e falha se a repetição não tiver ficado infinita.
9. `POST /api/v1/bootstrap/onboarding-sessions/{id}/complete` com **retry exponencial 3x (2/4/8s)** enviando `{session_token, machine_uuid}`. Falhas nesse notify são warning não-fatais (setup não morre).

### 5.4 Acompanhamento automático na UI (sem colar UUID)

Enquanto o setup roda na VM, **deixe a tela `/onboarding` aberta** no navegador:
- O card direito "Acompanhamento" faz polling a cada 5s.
- Quando a sessão transitar de `pending` → `completed`, a tela automaticamente preenche:
  - ✅ Sessão concluída
  - ✅ Máquina vinculada
  - ✅ Registrada
  - ✅ Pronta para Ansible
  - ✅ Último Heartbeat + Machine UUID (truncado com tooltip)
- Se a sessão expirar antes do notify (30min padrão), a UI mostra badge "Expirada" e botão "Criar nova sessão".

### 5.5 Como a máquina se mantém sincronizada (uma instalação, para sempre)

Depois do Setup, a máquina não precisa de mais nenhuma intervenção. Quem cuida disso é o
`SyncLab-Agent.ps1`, instalado em `C:\ProgramData\SyncLab\`, executado por **duas** Scheduled
Tasks que rodam como SYSTEM:

| Tarefa | Quando dispara |
| ------ | -------------- |
| `SyncLab.Heartbeat` | No boot, em todo logon, **a cada 2 minutos indefinidamente** e sempre que a máquina troca de rede (evento `NetworkProfile` 10000 → IP novo do DHCP chega em segundos) |
| `SyncLab.Watchdog`  | No boot e diariamente às 03:00 |

Três mecanismos garantem que a sincronia não se perca:

1. **Repetição infinita.** As tarefas são registradas por XML, com `<Repetition>` sem
   `<Duration>`. A versão anterior usava `Duration = 23h59`, então a repetição morria
   depois de ~1 dia e a máquina só reportava no boot seguinte — era a causa das
   reinstalações periódicas. O Setup agora relê a tarefa e falha se a repetição não
   tiver ficado infinita.
2. **Reparo mútuo.** Toda execução do agente reafirma as **duas** tarefas. Se alguém
   apagar, desabilitar ou desatualizar qualquer uma delas, a outra a recria no próximo
   ciclo (no máximo 2 minutos).
3. **Auto-registro.** Se o heartbeat receber `404` (máquina apagada pela UI, banco
   recriado), o agente reenvia `POST /machines/register` com o `machine_uuid` que já tem
   salvo. Como esse endpoint faz upsert por UUID/MAC, o registro volta sem duplicar nada
   e sem reinstalar o script.

O agente também garante o `sshd` de pé (senão a máquina apareceria online mas recusaria o
Ansible) e faz rotação dos próprios logs em `C:\ProgramData\SyncLab\logs\`.

Diagnóstico rápido numa máquina:

```powershell
Get-ScheduledTask SyncLab.Heartbeat, SyncLab.Watchdog | Select TaskName, State
(Get-ScheduledTask SyncLab.Heartbeat).Triggers.Repetition | Select Interval, Duration  # Duration precisa estar VAZIO
Get-Content C:\ProgramData\SyncLab\state.json          # last_success, last_ip, consecutive_failures
```

Para forçar uma execução agora: `Start-ScheduledTask SyncLab.Heartbeat`.

> **Cadência x limiar.** O agente reporta a cada 2 min e `SYNCLAB_HEARTBEAT_OFFLINE_MINUTES`
> (default 15) define quando o servidor considera a máquina offline. Mantenha o limiar em
> pelo menos 5x o intervalo — se ficar menor, a máquina pisca entre online e offline mesmo
> funcionando.

### 5.5 Inventário Ansible (opcional)

Para validar que o inventário foi gerado no Terminal A (backend):
```powershell
cd vm-connect-api
Get-Content .\app\ansible\inventory\inventory.yml
```
Você verá a máquina recém-cadastrada aparece no formato Ansible YAML.

---

## 6. Como rodar os testes

### Backend (54 testes)

```powershell
cd vm-connect-api
.\.venv\Scripts\python.exe -m pytest tests -q
```

Resultado esperado: `54 passed in ~30s`
- 12 auth + CORS
- 8 machines + 4 inventory + 2 heartbeat
- 6 bootstrap PK (chave pública)
- **19 onboarding-sessions** (criar, completar, 404/401/410/409, interpolação de setup script, ownership enforcement, download de setup com sessão)

### Frontend — typecheck, lint e build

```powershell
cd vm-connect-hub

# TypeScript (0 erros)
npx.cmd --no-install tsc -b

# Lint
npm.cmd run lint

# Build de produção (cliente + SSR)
npm.cmd run build
```

---

## 7. Troubleshooting comum

### 7.1 Erro de execução de scripts PowerShell (`Activate.ps1` bloqueado)

```powershell
# Execute apenas uma vez no PowerShell como usuário atual
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
```

Ou, alternativamente, rode Python direto sem ativar o venv:
```powershell
.\vm-connect-api\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

### 7.2 `sqlite3.OperationalError: no such table: users`

O banco não foi inicializado. Rode novamente:

```powershell
cd vm-connect-api
.\.venv\Scripts\python.exe init_db.py
```

Se continuar, apague `vm-connect-api\app\database\app.db` e rode init_db de novo.

### 7.3 CORS: `OPTIONS /api/v1/auth/... 400 Bad Request` ou `Blocked by CORS policy`

- Confirme que a porta do frontend realmente está na lista permitida. O backend agora aceita **qualquer porta** em `localhost/127.0.0.1/0.0.0.0/[::1]` via regex, então esse erro deve ter desaparecido.
- Se estiver usando **IP real da rede** (ex.: `192.168.0.10:5173`) ou **domínio externo**, configure:
  ```powershell
  $env:CORS_ALLOW_ORIGINS = "http://192.168.0.10:5173"
  ```
  e reinicie a API.
- Verifique os logs de CORS no terminal:
  ```
  INFO [vm_connect_api.cors] cors.request method=OPTIONS path=/api/v1/auth/register origin=...
  ```
  Esse log mostra exatamente qual `Origin` foi recebido.

### 7.4 Login sempre falha mesmo com credenciais certas

- No console do navegador → aba Network → veja a resposta do `/login`.
- Provavelmente é `SIAPE ou senha invalidos.` com status 401 — a API sempre retorna a **mesma mensagem** para SIAPE inexistente ou senha errada (anti-enumeração de contas).
- Confirme se o usuário realmente existe cadastrado, recadastre se necessário.

### 7.5 `bcrypt` falha ao instalar no Windows

Se `pip install -r requirements.txt` quebrar em bcrypt, certifique-se de:
- Estar com Python 3.10+ 64-bit (`python -c "import platform; print(platform.architecture())"`).
- Rodar `pip install --upgrade pip` antes.

### 7.6 Bootstrap retorna erro 401 ao baixar script
Os endpoints de download de script (`/bootstrap/scripts/*`) exigem autenticação Bearer.
- Baixe os scripts **sempre** pela tela de Onboarding após o login no frontend — o `machines.ts` injeta o token automaticamente e passa `?api_base_url=...` para interpolação da URL da API.
- Alternativamente, use os arquivos em `vm-connect-api/bootstrap-scripts/` localmente e defina a variável `$env:SYNCLAB_API_BASE_URL` na VM alvo antes de rodar.

### 7.7 Heartbeat não envia dados (Scheduled Task)
Para diagnosticar:
```powershell
# Lista a task
Get-ScheduledTask SyncLab.Heartbeat | Format-List *

# Logs rotativos
Get-Content C:\ProgramData\SyncLab\logs\heartbeat_$(Get-Date -Format yyyyMMdd).log -Tail 50
```

Se a task não existir, reexecute o Setup com `-Force`:
```powershell
.\SyncLab-Setup.ps1 -Force
```

### 7.8 Sessão de onboarding expirou antes de executar o script
- Sessões padrão duram 30 minutos (TTL customizável via `?ttl_minutes=` entre 1 e 120).
- **Solução:** na tela `/onboarding`, clique em **Descartar sessão** e depois em **Criar nova sessão e baixar setup**. Baixe um `SyncLab-Setup.ps1` fresco — cada download tem um `session_token` único vinculado a sessão nova.
- A sessão só pode ser completada **uma vez**; se o Setup foi executado em `-Force`, uma nova sessão precisa ser criada no frontend (a sessão antiga permanece `completed` ou `used`).

---

## 8. Endpoints principais da API

Base: `http://127.0.0.1:8000`

### 8.1 Autenticação (`/api/v1/auth`)

| Método | Caminho               | Descrição                              | Autenticação |
| ------ | --------------------- | -------------------------------------- | ------------ |
| GET    | `/health`             | Health check                           | Não          |
| GET    | `/docs`               | Swagger UI (teste os endpoints via navegador) | Livre |
| POST   | `/api/v1/auth/register` | Cria um novo usuário                | Não          |
| POST   | `/api/v1/auth/login`    | Retorna `access_token`               | Não          |
| GET    | `/api/v1/auth/me`       | Dados do usuário autenticado         | Sim (Bearer) |
| POST   | `/api/v1/auth/logout`   | Revoga a sessão atual                | Sim (Bearer) |
| GET    | `/items` / `/items/{id}` / POST `/items` | CRUD de exemplo             | Não          |

### 8.2 Máquinas — Bootstrap + Heartbeat (`/api/v1/machines` · `/api/v1/bootstrap`)

#### Rotas **públicas** (scripts PowerShell + notify de sessão)
| Método | Caminho                                                    | Descrição                                                                     | Autenticação |
| ------ | ---------------------------------------------------------- | ----------------------------------------------------------------------------- | ------------ |
| POST   | `/api/v1/machines/register`                                | Registra uma máquina nova e devolve UUID                                      | Não          |
| POST   | `/api/v1/machines/heartbeat`                               | Atualiza `last_seen` + campos dinâmicos                                       | Não          |
| GET    | `/api/v1/machines/{uuid}/status`                           | Retorna `{registered, ansible_ready, last_seen}` — sempre 200, polling onboarding | Não |
| GET    | `/api/v1/bootstrap/public-key`                             | Retorna chave pública Ed25519 (JSON ou `?format=text`)                        | Não          |
| POST   | `/api/v1/bootstrap/onboarding-sessions/{session_id}/complete` | Marca sessão `completed` com `{session_token, machine_uuid}` — usado pelo SyncLab-Setup.ps1 no final | Não (token no corpo garante posse) |

#### Rotas **protegidas** (UI administrativa — Bearer obrigatório)
| Método | Caminho                                                      | Descrição                                                                      | Autenticação |
| ------ | ------------------------------------------------------------ | ------------------------------------------------------------------------------ | ------------ |
| POST   | `/api/v1/bootstrap/onboarding-sessions`                      | Cria sessão temporária de onboarding (TTl default 30min, 1..120 via query)    | Sim (Bearer) |
| GET    | `/api/v1/bootstrap/onboarding-sessions/{session_id}`         | Polling de status — só retorna para o usuário dono da sessão (404 ownership)  | Sim (Bearer) |
| GET    | `/api/v1/bootstrap/scripts/synclab-setup.ps1`                | **NOVO** · Download do setup unificado; `?api_base_url=` + `?session_id=` → injeta `session_token` e interpola os 3 placeholders | Sim (Bearer) |
| GET    | `/api/v1/bootstrap/scripts/synclab-bootstrap.ps1`            | (Deprecated) Alias → entrega o `SyncLab-Setup.ps1` unificado                    | Sim (Bearer) |
| GET    | `/api/v1/bootstrap/scripts/synclab-heartbeat.ps1`            | (Deprecated) Alias → entrega o `SyncLab-Agent.ps1` (só para inspeção)           | Sim (Bearer) |
| GET    | `/api/v1/machines/machines`                                  | Lista todas as máquinas cadastradas                                            | Sim (Bearer) |
| GET    | `/api/v1/machines/{uuid}`                                    | Detalhe completo de uma máquina                                                | Sim (Bearer) |
| GET    | `/api/v1/bootstrap/inventory`                                | `{path, host_count, generated_at}` do inventário YAML                          | Sim (Bearer) |
| POST   | `/api/v1/bootstrap/inventory/refresh`                        | Força re-gerar o inventário do Ansible                                         | Sim (Bearer) |

---

## 9. Como reiniciar do zero (banco limpo)

```powershell
cd vm-connect-api
Remove-Item -Force .\app\database\app.db -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force .\app\ssh -ErrorAction SilentlyContinue
Remove-Item -Force .\app\ansible\inventory\inventory.yml -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe init_db.py
```

> Isso apaga chaves SSH, inventário e banco SQLite — necessário quando se quer simular um primeiro bootstrap limpo em novas VMs.

---

## 10. Próximos passos sugeridos

- Implementar perfis de usuário (admin vs comum) e autorização em rotas administrativas.
- Trocar localStorage + Bearer por cookie HTTPOnly/secure em produção.
- Criar tabela `machine_events` e integrar o histórico de eventos em `/status`.
- Implementar scripts `.sh` de Bootstrap/Heartbeat para Linux/macOS.
- Conectar o Ansible Runner a um ambiente real (WSL Linux com `ansible-playbook` no PATH).
- Implementar orquestração em massa (rodar playbooks em grupos de VMs selecionadas no Admin).
