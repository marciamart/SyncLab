# VM Connect API

Backend em Python para o projeto `vm-connect-hub`.

## Stack

- FastAPI
- SQLite
- Uvicorn
- Pydantic
- passlib[bcrypt]
- pytest + httpx (testes)

## Estrutura

```text
vm-connect-api/
  app/
    auth/
      __init__.py
      repository.py
      router.py
      security.py
      service.py
    database/
      app.db
    __init__.py
    database.py
    main.py
    schemas.py
  tests/
    test_auth_flow.py
    test_repositories.py
    test_security.py
  init_db.py
  requirements.txt
```

## Como rodar

```powershell
cd "c:\Users\Márcia Martins\OneDrive\Desktop\UFC\TCC\projeto\vm-connect-api"
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python init_db.py
uvicorn app.main:app --reload
```

A API ficará disponível em `http://127.0.0.1:8000` e a documentação interativa em `http://127.0.0.1:8000/docs`.

## Autenticação

- Formato de autenticação: Bearer Token via sessão opaca armazenada em banco.
- As senhas são armazenadas apenas como hash seguro (bcrypt) via `passlib`.
- Mensagens de erro de login são genéricas para evitar enumerar contas.
- Sessões possuem TTL padrão de 8 horas e podem ser revogadas via logout.

### Endpoints de autenticação (`/api/v1/auth`)

| Método | Caminho | Descrição | Autenticação |
| ------ | ------- | --------- | ------------ |
| POST | `/register` | Cria um novo usuário | Não |
| POST | `/login` | Retorna `access_token` para SIAPE e senha válidos | Não |
| GET | `/me` | Retorna o usuário autenticado | Sim |
| POST | `/logout` | Revoga a sessão atual | Sim |

### Exemplos de payload

#### Cadastro

```json
{
  "nome": "Administrador Silva",
  "siape": "123456",
  "senha": "SenhaForte123",
  "confirmar_senha": "SenhaForte123"
}
```

#### Login

```json
{
  "siape": "123456",
  "senha": "SenhaForte123"
}
```

#### Resposta de login

```json
{
  "access_token": "<token>",
  "token_type": "Bearer",
  "expires_at": "2026-01-01T12:00:00Z"
}
```

## Endpoints gerais

- `GET /health`
- `GET /items`
- `GET /items/{item_id}`
- `POST /items`

## Testes

```powershell
pip install -r requirements.txt
python -m pytest tests -q
```

A suíte atual cobre hash de senha, geração de sessões, repositórios e o fluxo completo de autenticação (cadastro, login, sessão, mensagens genéricas e logout).
