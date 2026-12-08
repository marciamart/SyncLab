# Login

## Objetivo

Permitir que usuários autorizados acessem a plataforma SyncLab de forma segura utilizando seu identificador institucional (SIAPE) e uma senha.

A funcionalidade também deve permitir o cadastro de novos usuários administrativos por meio da criação de uma conta, armazenando suas credenciais de forma segura para autenticações futuras.

Toda autenticação será realizada localmente pela aplicação, utilizando banco de dados SQLite durante o MVP.

---

# Contexto

O SyncLab é uma plataforma destinada exclusivamente à equipe de Tecnologia da Informação (TI) responsável pela administração dos laboratórios.

Como somente usuários autorizados podem executar ações administrativas, é necessário um mecanismo de autenticação simples, seguro e centralizado.

Cada usuário será identificado exclusivamente pelo número SIAPE, que representa um identificador único institucional.

Após autenticado, o usuário poderá acessar todas as funcionalidades administrativas disponíveis conforme seu perfil de acesso.

---

# Atores

## Usuário Administrativo

Representa os Técnicos Administrativos em Educação (TAEs), administradores de infraestrutura e demais profissionais autorizados a utilizar o sistema.

Permissões:

- Criar uma conta.
- Realizar login.
- Encerrar sessão.
- Acessar a plataforma após autenticação.

---

# Requisitos Funcionais

## RF-001 – Autenticação

O sistema deve permitir que um usuário realize autenticação utilizando exclusivamente:

- SIAPE
- Senha

Não deverá existir autenticação por:

- E-mail;
- Nome de usuário;
- CPF;
- Telefone.

O SIAPE será considerado o identificador único do usuário.

---

## RF-002 – Cadastro de Usuário

O sistema deve permitir que um novo usuário realize seu cadastro.

No cadastro deverão ser informados:

- Nome completo;
- SIAPE;
- Senha;
- Confirmação da senha.

Após o cadastro bem-sucedido, o usuário deverá estar apto para realizar login imediatamente.

---

## RF-003 – Validação do SIAPE

O sistema deverá impedir o cadastro de dois usuários com o mesmo SIAPE.

Caso o SIAPE já exista, deverá retornar mensagem apropriada ao usuário.

---

## RF-004 – Armazenamento Seguro

A senha nunca deverá ser armazenada em texto puro.

O sistema deverá armazenar apenas seu hash utilizando algoritmo seguro.

---

## RF-005 – Login

Após informar SIAPE e senha válidos, o sistema deverá:

- autenticar o usuário;
- criar uma sessão autenticada;
- permitir acesso às funcionalidades protegidas.

---

## RF-006 – Credenciais Inválidas

Caso o SIAPE não exista ou a senha esteja incorreta, o sistema deverá negar o acesso.

A mensagem apresentada ao usuário não deverá informar qual dos dois campos está incorreto.

Exemplo:

> SIAPE ou senha inválidos.

---

## RF-007 – Sessão

Após autenticação, o sistema deverá manter a sessão do usuário ativa até que:

- o usuário realize logout;
- a sessão expire;
- ocorra invalidação da sessão.

---

## RF-008 – Logout

O sistema deverá permitir que o usuário encerre sua sessão.

Após o logout, qualquer tentativa de acessar páginas protegidas deverá redirecionar para a tela de login.

---

# Critérios de Aceite

### CA-001

Dado um SIAPE cadastrado

Quando informar a senha correta

Então o sistema deverá autenticar o usuário.

---

### CA-002

Dado um SIAPE inexistente

Quando tentar realizar login

Então o sistema deverá negar o acesso.

---

### CA-003

Dado um SIAPE existente

Quando informar senha incorreta

Então o sistema deverá negar o acesso.

---

### CA-004

Dado um novo usuário

Quando preencher corretamente o formulário de cadastro

Então sua conta deverá ser criada com sucesso.

---

### CA-005

Dado um SIAPE já cadastrado

Quando tentar criar uma nova conta

Então o sistema deverá impedir o cadastro.

---

### CA-006

Dado um usuário autenticado

Quando acessar uma página protegida

Então o acesso deverá ser permitido.

---

### CA-007

Dado um usuário não autenticado

Quando acessar uma rota protegida

Então deverá ser redirecionado para a tela de login.

---

### CA-008

Após realizar logout

O usuário não deverá acessar páginas protegidas sem uma nova autenticação.

---

# Fora do Escopo

Esta funcionalidade não contempla:

- Login via Google;
- Login via Microsoft;
- Login por LDAP ou Active Directory;
- Login utilizando e-mail;
- Login utilizando CPF;
- Autenticação em dois fatores (2FA);
- Recuperação de senha por e-mail;
- Controle avançado de permissões;
- Autenticação biométrica;
- Single Sign-On (SSO).

Essas funcionalidades poderão ser adicionadas em versões futuras.

---

# Notas Técnicas

## Backend

- Desenvolvido em Python utilizando FastAPI 0.110+.
- **Arquitetura modular por domínio**: `auth/`, `machines/`, `sync/`, `bootstrap/`, `ansible/`, `inventory/` (cada um contendo no máximo router + service + repository + __init__). NÃO há uma "camada de serviços" central nem "camada de repositórios" central.
- API REST com prefixo global `/api/v1/` em todos os routers.
- CORS configurado para origens localhost:5173, :4173, :3000.

---

## Banco de Dados

Durante o MVP será utilizado **SQLite (arquivo único `app.db`), sem ORM (SQLAlchemy). Todas as queries são `sqlite3.Connection` com `row_factory = sqlite3.Row` e `PRAGMA foreign_keys = ON`.

### Tabela REAL de users (confirmada em `database.py`, 100% fiel):

```sql
CREATE TABLE IF NOT EXISTS users (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    nome           TEXT NOT NULL,
    siape          TEXT NOT NULL UNIQUE,
    password_hash  TEXT NOT NULL,
    created_at     TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at     TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_users_siape ON users(siape);
```

O campo **siape** possui restrição UNIQUE (índice explícito `idx_users_siape`).

### Outras tabelas REAL existentes no banco:

| Tabela | Propósito |
|--------|-----------|
| `sessions` | Sessões autenticadas (token hash SHA-256, expiração, revoked_at, FK → users) |
| `machines` | Inventário de VMs cadastradas (machine_uuid UNIQUE, ansible_ready, bootstrap_completed) |
| `onboarding_sessions` | Sessões temporárias QR code / demonstração TCC |
| `sync_jobs` | Histórico de execuções Ansible (progresso 0-100, status, logs) |
| `items` | Demo CRUD boilerplate inicial (não faz parte do core) |

---

## Segurança

- Utilizar hash de senha (bcrypt ou Argon2).
- Nunca armazenar senhas em texto puro.
- Nunca retornar informações que indiquem se o erro ocorreu no SIAPE ou na senha.
- Validar todos os dados recebidos pela API.

---

## Frontend

A tela de autenticação deverá conter:

### Login

Campos:

- SIAPE
- Senha

Botões:

- Entrar
- Criar conta

---

### Cadastro

Campos:

- Nome completo
- SIAPE
- Senha
- Confirmar senha

Botões:

- Criar conta
- Voltar para login

Após cadastro realizado com sucesso, o usuário deverá ser redirecionado automaticamente para a tela de login.

---

## Integração Frontend ↔ Backend

O frontend deverá consumir a API REST utilizando requisições HTTP.

Endpoints previstos:

POST /api/v1/auth/login

POST /api/v1/auth/register

POST /api/v1/auth/logout

GET /api/v1/auth/me

Toda validação deverá ser realizada inicialmente no frontend para melhorar a experiência do usuário e novamente no backend para garantir segurança.

As mensagens de erro retornadas pela API deverão ser exibidas de forma clara e amigável na interface.

---

## Persistência

Toda a persistência de usuários será realizada no banco SQLite.

O acesso ao banco deverá ocorrer exclusivamente através da camada de repositório da aplicação, mantendo o desacoplamento entre as regras de negócio e a camada de persistência.

---

## Observações

Esta especificação representa o MVP do módulo de autenticação.

A arquitetura foi projetada para permitir futuras evoluções, como migração para PostgreSQL, autenticação institucional via LDAP/Active Directory e implementação de controle de acesso baseado em papéis (RBAC), sem necessidade de alterações significativas na estrutura da aplicação.