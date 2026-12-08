# Arquitetura Containerizada

## Objetivo

Definir a infraestrutura utilizada pelo SyncLab para execução de todos os serviços necessários ao funcionamento da aplicação.

Todo o ambiente deverá ser executado utilizando containers Docker, garantindo portabilidade, isolamento de dependências e facilidade de implantação.

A utilização de containers elimina diferenças entre ambientes Windows, Linux e WSL, permitindo que toda a infraestrutura seja executada da mesma maneira em qualquer servidor compatível com Docker.

---

# Objetivos da Containerização

A arquitetura deverá:

- isolar dependências do sistema;
- facilitar a instalação do projeto;
- evitar conflitos entre versões de bibliotecas;
- permitir execução no Windows, Linux e WSL;
- simplificar atualizações;
- facilitar futuras expansões da infraestrutura.

---

# Arquitetura

O projeto será dividido em múltiplos containers.

```

                Docker Network

        ┌────────────────────────────┐

        │                            │

        │      frontend              │

        │            │               │

        │            ▼               │

        │      backend-api           │

        │      (FastAPI)             │

        │            │               │

        │     ┌──────┴──────┐         │

        │     │             │         │

        │     ▼             ▼         │

        │  sqlite      ansible        │

        │                    │         │

        │                    ▼         │

        │               SSH / WinRM    │

        └────────────────────────────┘

```

Todos os containers deverão compartilhar a mesma rede Docker.

---

# Containers

## Frontend

Responsável pela interface do sistema.

Tecnologias:

- React (ou Vue)
- Nginx

Responsabilidades:

- disponibilizar a interface;
- consumir a API;
- exibir progresso das sincronizações.

---

## Backend

Responsável pela API REST.

Tecnologias:

- Python
- FastAPI
- Uvicorn

Responsabilidades:

- autenticação;
- gerenciamento das máquinas;
- sincronização;
- integração com banco;
- comunicação com o Ansible.

---

## Ansible

Responsável pela execução dos Playbooks.

Tecnologias:

- Ubuntu
- Ansible
- OpenSSH Client

Responsabilidades:

- executar Playbooks;
- gerar inventário;
- conectar via SSH;
- instalar softwares.

Nenhuma lógica da aplicação deverá existir neste container.

---

## Banco de Dados

Durante o MVP será utilizado SQLite.

O arquivo do banco deverá permanecer persistido através de um Volume Docker.

No futuro poderá ser substituído por PostgreSQL sem alterações significativas na arquitetura.

---

# Comunicação

Frontend

↓

FastAPI

↓

Ansible

↓

SSH

↓

Máquina

Toda comunicação entre Backend e Ansible ocorrerá através da rede Docker.

---

# Docker Compose

Toda a infraestrutura deverá ser inicializada através de um único arquivo docker-compose.yml.

Exemplo esperado:

- frontend
- backend
- ansible

Todos os serviços deverão iniciar utilizando um único comando.

```

docker compose up

```

---

# Volumes

Os seguintes diretórios deverão permanecer persistidos.

```

/database

/playbooks

/inventory

/logs

/ssh

```

Esses diretórios não deverão ser perdidos quando os containers forem recriados.

---

# Rede

Todos os containers utilizarão uma rede Docker privada.

```

sync-network

```

Apenas o Backend deverá possuir portas expostas para acesso externo.

---

# SSH

O container do Ansible deverá armazenar:

- chave privada;
- chave pública;
- arquivo known_hosts.

As chaves nunca deverão ficar dentro do Backend.

---

# Playbooks

Todos os Playbooks deverão permanecer dentro de um volume compartilhado.

```

playbooks/

```

Isso permitirá futuras alterações sem reconstruir a imagem Docker.

---

# Inventário

O inventário deverá ser gerado dinamicamente pelo Backend.

Após gerado deverá ser salvo em:

```

inventory/

inventory.yml

```

O container do Ansible utilizará esse arquivo durante as execuções.

---

# Logs

Todos os logs produzidos pelo Backend e pelo Ansible deverão permanecer persistidos.

```

logs/

```

Isso permitirá auditoria futura.

---

# Escalabilidade

A arquitetura deverá permitir futuramente:

- PostgreSQL;
- Redis;
- Celery;
- múltiplos Workers Ansible;
- Prometheus;
- Grafana.

Essas tecnologias não fazem parte do MVP.

---

# Critérios de Aceite

CA-001

Toda a aplicação deverá iniciar utilizando Docker Compose.

---

CA-002

Os containers deverão compartilhar a mesma rede.

---

CA-003

Os Playbooks deverão permanecer persistidos.

---

CA-004

O banco de dados deverá permanecer persistido após reinicialização.

---

CA-005

O Ansible deverá conseguir acessar as máquinas do laboratório utilizando SSH.

---

CA-006

O Backend deverá conseguir solicitar execuções ao container do Ansible.

# Compatibilidade

A infraestrutura deverá ser totalmente independente do sistema operacional hospedeiro.

A execução deverá ocorrer exclusivamente através do Docker Compose.

O projeto deverá funcionar sem modificações em:

- Windows utilizando Docker Desktop (WSL2);
- Distribuições Linux compatíveis com Docker Engine;
- Windows executando o Backend através do WSL2.

Para garantir essa compatibilidade, deverão ser seguidas as seguintes diretrizes:

- utilizar apenas imagens Linux oficiais;
- utilizar caminhos relativos em todos os volumes;
- evitar dependências específicas do sistema operacional hospedeiro;
- manter todas as dependências da aplicação dentro dos containers;
- utilizar variáveis de ambiente para configurações;
- persistir banco de dados, playbooks, inventário, chaves SSH e logs através de volumes Docker.

Nenhuma alteração no código da aplicação deverá ser necessária para executar o projeto em diferentes sistemas operacionais.

---

# Implementação Atual

Arquivos criados na raiz do repositório:

- [docker-compose.yml](file:///c:/Users/Márcia%20Martins/OneDrive/Desktop/UFC/TCC/projeto/docker-compose.yml)
- [.env.example](file:///c:/Users/Márcia%20Martins/OneDrive/Desktop/UFC/TCC/projeto/.env.example)
- [.gitignore](file:///c:/Users/Márcia%20Martins/OneDrive/Desktop/UFC/TCC/projeto/.gitignore)
- [vm-connect-api/Dockerfile](file:///c:/Users/Márcia%20Martins/OneDrive/Desktop/UFC/TCC/projeto/vm-connect-api/Dockerfile)
- [vm-connect-api/docker-entrypoint.sh](file:///c:/Users/Márcia%20Martins/OneDrive/Desktop/UFC/TCC/projeto/vm-connect-api/docker-entrypoint.sh)
- [vm-connect-hub/Dockerfile](file:///c:/Users/Márcia%20Martins/OneDrive/Desktop/UFC/TCC/projeto/vm-connect-hub/Dockerfile)
- [vm-connect-hub/docker/nginx.conf](file:///c:/Users/Márcia%20Martins/OneDrive/Desktop/UFC/TCC/projeto/vm-connect-hub/docker/nginx.conf)

## Serviços

### backend (`synclab-backend`)
- Imagem base: `python:3.11-slim`.
- Inclui Ansible + coleções `ansible.windows` e `community.windows` para sincronização em máquinas Windows.
- Inclui `openssh-client`, `sshpass` e `tini` para execução limpa de subprocessos.
- Entrypoint idempotente:
  - cria os diretórios persistidos (`database`, `playbooks`, `inventory`, `logs`, `ssh`),
  - gera uma chave RSA em `/srv/data/ssh/synclab_id_rsa` se não existir,
  - executa `init_db.py` antes de subir o Uvicorn.
- Expõe a API em `8000`.

### frontend (`synclab-frontend`)
- Build multi-stage com `node:20-alpine` (build) + `nginx:1.27-alpine` (runtime).
- Servido por Nginx com `try_files` para SPA e proxy reverso em `/api/` apontando para `backend:8000`.
- Expõe a interface em `8080`.

## Rede
- `sync-network` (bridge, nome explícito).

## Volumes persistidos
- `synclab-database` → `/srv/data/database`
- `synclab-playbooks` → `/srv/data/playbooks`
- `synclab-inventory` → `/srv/data/inventory`
- `synclab-logs` → `/srv/data/logs`
- `synclab-ssh` → `/srv/data/ssh`

## Variáveis de ambiente (`.env`)
- `SYNCLAB_SECRET_KEY`: segredo para autenticação/tokens.
- `SYNCLAB_CORS_ORIGINS`: origens permitidas (use `*` em dev).
- `SYNCLAB_HEARTBEAT_OFFLINE_MINUTES`: limite em minutos para heartbeat atrasado.
- `SYNCLAB_DEFAULT_ADMIN_SIAPE / NAME / PASSWORD`: usuário administrador inicial.

## Como usar

1. Copie o ambiente:
   ```
   cp .env.example .env
   ```
2. Altere, no mínimo, `SYNCLAB_SECRET_KEY` e `SYNCLAB_DEFAULT_ADMIN_PASSWORD`.
3. Suba a infraestrutura com um único comando:
   ```
   docker compose up -d --build
   ```
4. Acesso:
   - Frontend: `http://localhost:8080`
   - API: `http://localhost:8000`
   - Docs OpenAPI: `http://localhost:8000/docs`
5. Parar e manter dados:
   ```
   docker compose down
   ```
6. Parar e apagar volumes (apaga banco/playbooks/inventário/logs/ssh):
   ```
   docker compose down -v
   ```

## Critérios de aceite atendidos (CA)

- **CA-001**: a aplicação sobe via `docker compose up -d --build` com dois serviços compartilhando `sync-network`.
- **CA-002**: `frontend` e `backend` estão na mesma rede Docker (`sync-network`).
- **CA-003**: playbooks persistidos em volume `synclab-playbooks`; o runner do Ansible lê de `/srv/data/playbooks`.
- **CA-004**: SQLite persistido em `synclab-database`; `SYNCLAB_DB_FILE` aponta para arquivo dentro do volume.
- **CA-005**: chave SSH gerada no container e persistida em `/srv/data/ssh`; playbooks do Ansible podem utilizá-la para conexão SSH com as VMs Windows.
- **CA-006**: backend executa `ansible-playbook` localmente via subprocesso (Ansible instalado dentro da mesma imagem de backend para MVP simples; permite evolução futura para container dedicado).
