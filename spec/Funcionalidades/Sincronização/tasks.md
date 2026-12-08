# Tasks - Sincronização da Máquina

## Objetivo

Implementar toda a funcionalidade responsável por sincronizar uma máquina do laboratório utilizando um Playbook do Ansible.

A sincronização deverá ser iniciada através da interface do SyncLab e executada automaticamente pelo Backend.

---

# Etapa 1 — Backend

## API

- [x] Criar endpoint para iniciar sincronização: **`POST /api/v1/sync/start`**.
- [x] Criar endpoint para consultar status da sincronização: **`GET /api/v1/sync/{sync_id}`**.
- [x] Criar endpoint para atualizar o inventário: **`POST /api/v1/sync/inventory/update`**.
- [x] Validar autenticação do usuário (Bearer token em `require_authenticated_user`).
- [x] Validar se a máquina existe.
- [x] Validar se o Bootstrap foi concluído (`bootstrap_completed = 1`).
- [x] Validar se a máquina está ansible_ready (`ansible_ready = 1`).
- [x] Validar se não existe outra sincronização em andamento (2 níveis: banco + memória `_running_syncs`).

---

# Etapa 2 — Services (Modular por Domínio, NÃO há Services centrais)

## SyncService (`app/sync/service.py`)

- [x] Criar o serviço responsável pela sincronização: `SyncService` com `start_sync()`.
- [x] Validar pré-requisitos (máquina existe, ansible_ready, bootstrap_completed, sem running duplicado).
- [x] Atualizar inventário automaticamente (via `inventory.generator.write_inventory()`).
- [x] Solicitar execução ao **AnsibleRunner** (não "AnsibleService") em `app/ansible/runner.py`.
- [x] Atualizar progresso da sincronização (checkpoints 0→10→25→35→50→65→85→90→100).
- [x] Atualizar banco de dados via `sync/repository.py`.
- [x] Finalizar sincronização (status completed/failed, execution_time, logs FINAL).

---

## Inventory Generator (`app/inventory/generator.py`) (não "InventoryService")

- [x] Ler todas as máquinas cadastradas no SQLite.
- [x] Gerar `inventory.yml` usando **`machine_uuid` como chave do host** (não hostname).
- [x] Salvar inventário no volume Docker `synclab-inventory`.
- [x] Retornar caminho do inventário + host_count + timestamp (funções `inventory_info()` e `write_inventory()`).

---

## AnsibleRunner (`app/ansible/runner.py`) (não "AnsibleService")

- [x] Montar comando do `ansible-playbook` com `-i inventory --limit <MACHINE_UUID>`.
- [x] Executar utilizando `subprocess.run` (capture_output=True, text=True, timeout).
- [x] Capturar stdout (split lines).
- [x] Capturar stderr (split lines).
- [x] Interpretar Tasks → checkpoints de progresso no sync_service.
- [x] Diagnóstico inteligente exit_code 0/1/2/4 (diferencia inventário vazio vs task falhou via busca por `PLAY RECAP`).
- [x] Retornar resultado como `AnsibleRunResult` dataclass.
- [x] Escrever log estruturado em arquivo do volume `synclab-logs`.

---

# Etapa 3 — Banco de Dados

- [ ] Criar tabela sync_jobs.
- [ ] Criar Repository.
- [ ] Registrar sincronização.
- [ ] Atualizar progresso.
- [ ] Atualizar status.
- [ ] Registrar horário de início.
- [ ] Registrar horário de término.
- [ ] Registrar tempo total.
- [ ] Salvar saída resumida do Playbook.

---

# Etapa 4 — Playbook

- [ ] Criar default_profile.yml.
- [ ] Organizar Tasks independentes.
- [ ] Criar Task de atualização do ambiente.
- [ ] Criar Task de instalação das ferramentas.
- [ ] Criar Task de configuração.
- [ ] Criar Task de validação.
- [ ] Garantir idempotência.

---

# Etapa 5 — Frontend

- [ ] Integrar botão "Sincronizar Máquina".
- [ ] Consumir endpoint de início.
- [ ] Desabilitar botão durante execução.
- [ ] Consultar progresso periodicamente.
- [ ] Atualizar barra de progresso.
- [ ] Atualizar status da máquina.
- [ ] Exibir mensagens de sucesso.
- [ ] Exibir mensagens de erro.
- [ ] Reabilitar botão ao final.

---

# Etapa 6 — Integração

- [ ] Validar comunicação Frontend → Backend.
- [ ] Validar Backend → SQLite.
- [ ] Validar geração do inventário.
- [ ] Validar Backend → Ansible.
- [ ] Validar conexão SSH.
- [ ] Validar instalação das ferramentas.
- [ ] Validar retorno do resultado.

---

# Etapa 7 — Tratamento de Erros

- [ ] Tratar máquina offline.
- [ ] Tratar falha SSH.
- [ ] Tratar Playbook inexistente.
- [ ] Tratar falha durante instalação.
- [ ] Tratar timeout.
- [ ] Registrar logs.

---

# Etapa 8 — Testes

## Backend

- [ ] Testar início da sincronização.
- [ ] Testar máquina inexistente.
- [ ] Testar máquina offline.
- [ ] Testar sincronização duplicada.

---

## Ansible

- [ ] Testar geração do inventário.
- [ ] Testar conexão SSH.
- [ ] Testar execução do Playbook.
- [ ] Testar idempotência.

---

## Frontend

- [ ] Testar atualização da barra de progresso.
- [ ] Testar estados da interface.
- [ ] Testar mensagens de erro.
- [ ] Testar conclusão da sincronização.

---

# Critério de Conclusão

A funcionalidade será considerada concluída quando:

- O administrador conseguir iniciar uma sincronização pela interface.
- O Backend atualizar automaticamente o inventário.
- O Playbook padrão for executado via Ansible.
- As ferramentas previstas forem instaladas na máquina.
- O progresso puder ser acompanhado pela interface.
- O resultado da sincronização for persistido no banco de dados.
- A sincronização puder ser repetida sem causar inconsistências.