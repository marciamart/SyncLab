# Tasks - Conexão da Máquina

## Objetivo

Implementar toda a funcionalidade responsável por integrar uma máquina ao SyncLab, registrá-la no sistema e prepará-la para gerenciamento remoto através do Ansible.

---

# Etapa 1 — Bootstrap

## Script PowerShell

- [ ] Criar estrutura inicial do Bootstrap.
- [ ] Validar execução como Administrador.
- [ ] Verificar se o Bootstrap já foi executado anteriormente.
- [ ] Implementar mecanismo de idempotência.

---

## Configuração da Máquina

- [ ] Instalar/OpenSSH Server quando necessário.
- [ ] Configurar inicialização automática do serviço SSH.
- [ ] Liberar porta SSH no Firewall.
- [ ] Baixar a chave pública do servidor.
- [ ] Adicionar a chave pública ao arquivo `authorized_keys`.
- [ ] Validar se a autenticação por chave está funcionando.

---

## Registro da Máquina

- [ ] Coletar hostname.
- [ ] Coletar endereço IP.
- [ ] Coletar endereço MAC.
- [ ] Coletar sistema operacional.
- [ ] Enviar solicitação de registro para a API.
- [ ] Receber o Machine UUID.
- [ ] Criar o arquivo `machine.json`.
- [ ] Persistir as informações locais.

---

# Etapa 2 — Heartbeat

- [ ] Criar script de Heartbeat.
- [ ] Ler Machine UUID.
- [ ] Coletar informações atualizadas da máquina.
- [ ] Implementar envio do Heartbeat para a API.
- [ ] Implementar tratamento de falhas.
- [ ] Registrar logs locais.

---

## Agendamento

- [ ] Criar Scheduled Task do Windows.
- [ ] Configurar execução na inicialização.
- [ ] Permitir futura configuração por intervalo.

---

# Etapa 3 — Backend

## Endpoints

- [x] Implementar `POST /api/v1/machines/register`.
- [x] Implementar `POST /api/v1/machines/heartbeat`.
- [x] Implementar `GET /api/v1/bootstrap/public-key` (com ?format=text|json opcional).
- [x] Implementar `GET /api/v1/machines/{machine_uuid}`.
- [x] Implementar `GET /api/v1/machines/{machine_uuid}/status` (sem auth, resumido).
- [x] Implementar `GET /api/v1/machines` (lista todas, com auth).
- [x] Implementar Onboarding Sessions em `/api/v1/bootstrap/onboarding-sessions/...`.
- [x] Implementar download scripts em `/api/v1/bootstrap/scripts/synclab-{setup,bootstrap,heartbeat}.ps1`.
- [x] Implementar inventário: `GET /api/v1/bootstrap/inventory` e `POST /api/v1/bootstrap/inventory/refresh`.

---

## Regras de Negócio

- [ ] Gerar Machine UUID.
- [ ] Validar duplicidade.
- [ ] Atualizar endereço IP.
- [ ] Atualizar `last_seen`.
- [ ] Atualizar `ansible_ready`.
- [ ] Registrar eventos importantes.

---

# Etapa 4 — Banco de Dados

- [x] Criar tabela `machines` (via `CREATE TABLE IF NOT EXISTS` em `init_db()`).
- [x] Criar índices `idx_machines_uuid`, `idx_machines_hostname`, `idx_machines_ip`.
- [x] Criar tabela `onboarding_sessions` + 4 índices.
- [x] Implementar `machines/repository.py` e `bootstrap/sessions.py`.
- [x] Criar camada de acesso aos dados via `sqlite3.Connection` (sem ORM).
- [x] **NÃO usa sistema de migrations.** Tudo é `CREATE TABLE IF NOT EXISTS` em `database.py` (saiu do escopo do MVP).

---

# Etapa 5 — Inventário do Ansible

- [x] Criar gerador dinâmico de inventário em `inventory/generator.py`.
- [x] Ler máquinas do SQLite (todas as máquinas com UUID).
- [x] Gerar arquivo `inventory.yml` (host identificado por **machine_uuid, não hostname**).
- [x] Atualizar inventário: startup do container + ANTES de cada sync (refresh automático), e via endpoint manual.

---

# Etapa 6 — Integração com o Ansible

- [ ] Configurar autenticação SSH.
- [ ] Validar conectividade das máquinas.
- [ ] Criar executor de Playbooks.
- [ ] Registrar logs das execuções.
- [ ] Atualizar status da máquina após sincronizações.

---

# Etapa 7 — Integração com o Frontend

- [ ] Integrar botão "Baixar Script".
- [ ] Implementar endpoint de download.
- [ ] Implementar consulta de status da máquina.
- [ ] Atualizar automaticamente a tela de onboarding.
- [ ] Exibir mensagens de sucesso e erro.

---

# Etapa 8 — Testes

## Bootstrap

- [ ] Testar primeira execução.
- [ ] Testar reexecução (idempotência).
- [ ] Testar ausência de privilégios administrativos.

---

## API

- [ ] Testar registro de máquina.
- [ ] Testar Heartbeat.
- [ ] Testar atualização de IP.
- [ ] Testar máquina inexistente.
- [ ] Testar validação de dados.

---

## Integração

- [ ] Validar comunicação Bootstrap → API.
- [ ] Validar atualização do SQLite.
- [ ] Validar geração do inventário.
- [ ] Validar conexão SSH.
- [ ] Validar execução de um Playbook de teste.

---

# Critério de Conclusão

A funcionalidade será considerada concluída quando:

- O Bootstrap preparar corretamente uma máquina para gerenciamento remoto.
- A máquina for registrada na API.
- O Heartbeat mantiver o inventário atualizado.
- O SQLite refletir corretamente o estado das máquinas.
- O inventário do Ansible for gerado automaticamente.
- O Ansible conseguir executar Playbooks utilizando SSH.
- A interface de onboarding reconhecer automaticamente a conclusão do processo e liberar o acesso ao painel.