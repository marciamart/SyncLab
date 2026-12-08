# Frontend - Sincronização da Máquina

## Objetivo

Descrever o comportamento da interface responsável por iniciar e acompanhar a sincronização de uma máquina cadastrada no SyncLab.

> ⚠️ **Situação atual (2026-08-14):** O diretório `vm-connect-frontend/` ainda **NÃO CONTÉM código implementado**. Este documento descreve o **design da interface alvo** (UX desejada) para o frontend, a ser construído. Serve como especificação UI/UX.

Esta documentação descreve sua integração com o Backend.

---

# Contexto

Após o Bootstrap e o registro da máquina, o administrador poderá acessar o painel do SyncLab para iniciar a sincronização.

Toda comunicação ocorrerá através da API.

O Frontend nunca executará comandos do Ansible diretamente.

---

# Componentes da Interface

## Indicadores Superiores

A interface deverá apresentar:

- Total de máquinas cadastradas;
- Máquinas online;
- Quantidade de hosts presentes no inventário.

Essas informações deverão ser obtidas através da API.

---

## Botão "Atualizar Inventário"

Ao clicar no botão, o Frontend deverá solicitar ao Backend a reconstrução do inventário do Ansible:

```
POST /api/v1/sync/inventory/update          # (opção 1)
  -- OU --
POST /api/v1/bootstrap/inventory/refresh    # (opção 2)
```

Ambos os endpoints fazem a mesma coisa (regeneram inventário + retornam `InventoryFile`). Após a conclusão deverá atualizar os indicadores da tela.

---

## Botão "Sincronizar Máquina"

Ao clicar neste botão deverá ocorrer a seguinte sequência:

1. Desabilitar o botão.
2. Iniciar a sincronização: **`POST /api/v1/sync/start`** body = `{ machine_uuid }`.
3. Receber `{ sync_id, status: running }` com HTTP 201.
4. Polling loop: **`GET /api/v1/sync/{sync_id}`** a cada 2 segundos → atualiza barra de progresso.
5. Atualizar o status da máquina (quando `SyncStatusResponse.status` = completed/failed).
6. Habilitar novamente o botão ao final.

---

# Barra de Progresso

A barra deverá representar a execução do Playbook.

Os passos exibidos serão:

- Verificando conexão com o servidor;
- Preparando inventário;
- Instalando dependências;
- Configurando ambiente;
- Finalizando sincronização.

Cada etapa deverá ser marcada automaticamente conforme o Backend informar o progresso.

---

# Status Atual

O painel lateral deverá apresentar:

- Nome da máquina;
- Endereço IP;
- Estado da conexão;
- Sistema operacional;
- Status do Ansible;
- Data do último Heartbeat.

Essas informações deverão ser atualizadas automaticamente após cada sincronização.

---

# Atualização da Interface

Durante a sincronização o Frontend deverá consultar periodicamente a API para obter o progresso da execução.

O intervalo recomendado será de dois segundos.

Quando o processo terminar, a consulta deverá ser encerrada automaticamente.

---

# Tratamento de Erros

Caso ocorra qualquer falha, a interface deverá:

- interromper a barra de progresso;
- informar o motivo do erro;
- habilitar novamente o botão de sincronização;
- manter o histórico visual da tentativa.

---

# Estados da Interface

## Pronto

A máquina está apta para sincronização.

Botão habilitado.

---

## Sincronizando

Existe uma sincronização em andamento.

Botão desabilitado.

Barra de progresso ativa.

---

## Concluído

A sincronização terminou com sucesso.

Todas as etapas deverão aparecer como concluídas.

---

## Erro

A sincronização foi interrompida.

A interface deverá indicar a etapa em que ocorreu a falha.

---

# Critérios de Aceite

CA-001

O botão "Sincronizar Máquina" deverá iniciar a sincronização.

---

CA-002

A barra de progresso deverá refletir o estado da execução.

---

CA-003

O painel de status deverá ser atualizado automaticamente.

---

CA-004

Não deverá ser possível iniciar múltiplas sincronizações simultaneamente.

---

CA-005

Ao término da execução a interface deverá retornar ao estado "Pronto".

---

# Futuras Evoluções

A arquitetura deverá permitir futuramente:

- seleção de softwares pela interface;
- criação de perfis de instalação;
- sincronização de múltiplas máquinas;
- exibição de logs em tempo real;
- histórico completo de sincronizações.

Essas funcionalidades não fazem parte do MVP.