# Heartbeat

## Objetivo

O Heartbeat é o processo responsável por manter o inventário de máquinas do SyncLab atualizado.

Sua função é informar periodicamente ao servidor que a máquina continua disponível, além de atualizar informações que podem sofrer alterações ao longo do tempo, como endereço IP, hostname ou versão do sistema operacional.

O Heartbeat não possui qualquer responsabilidade relacionada à configuração inicial da máquina, instalação de softwares ou execução de Playbooks do Ansible.

Essas responsabilidades pertencem ao Bootstrap e ao módulo de Sincronização.

---

# Contexto

Após o Bootstrap ser executado com sucesso, a máquina já está apta para ser gerenciada pelo servidor.

Entretanto, informações como endereço IP podem mudar ao longo do tempo devido ao DHCP da rede do laboratório.

Para evitar inconsistências no inventário utilizado pelo Ansible, cada máquina deverá informar periodicamente seu estado atual ao servidor.

O Heartbeat possui exatamente essa responsabilidade.

---

# Responsabilidades

O Heartbeat deverá:

- Identificar a máquina através do Machine UUID.
- Descobrir o endereço IP atual.
- Coletar informações básicas do computador.
- Enviar essas informações para a API.
- Atualizar a data do último contato com o servidor.
- **Reafirmar as Tarefas Agendadas** `SyncLab.Heartbeat` e `SyncLab.Watchdog`, recriando qualquer uma que esteja ausente, desabilitada ou desatualizada.
- **Re-registrar a máquina** quando a API responder `404`, reenviando o `machine_uuid` já persistido.
- Garantir que o serviço `sshd` esteja em execução.
- Encerrar sua execução.

O Heartbeat não deverá permanecer executando continuamente.

## Auto-suficiência

Uma única execução do Bootstrap deverá bastar. O Heartbeat não poderá depender de reinstalação para continuar funcionando após reinícios, trocas de IP, indisponibilidade da API ou recriação do banco do servidor.

---

# Frequência de Execução

O Heartbeat deverá ser executado:

- A cada **2 minutos**, de forma **indefinida** (sem data de expiração).
- Sempre que o computador iniciar.
- Em todo logon de usuário.
- Sempre que a máquina ingressar em uma rede (evento `Microsoft-Windows-NetworkProfile/Operational` ID 10000), para que uma troca de IP por DHCP chegue ao inventário em segundos.

A execução será realizada pela Tarefa Agendada `SyncLab.Heartbeat`, criada durante o Bootstrap.

## Regra de cadência

O limiar de offline do servidor (`SYNCLAB_HEARTBEAT_OFFLINE_MINUTES`, default **15 min**) deverá ser de no mínimo **5x** o intervalo do Heartbeat.

Se o intervalo for maior que o limiar, a máquina alterna entre online e offline mesmo funcionando corretamente.

---

# Fluxo de Execução

O Heartbeat deverá seguir o fluxo abaixo.

1. Ler o arquivo machine.json.
2. Verificar a existência do Machine UUID.
3. Coletar informações da máquina.
4. Descobrir o endereço IP atual.
5. Enviar os dados para a API.
6. Registrar o resultado da operação.
7. Encerrar a execução.

---

# Informações Coletadas (100% fiel ao `MachineHeartbeatRequest` Pydantic em schemas.py)

O Heartbeat coleta e envia **apenas estes campos** (nenhum "usuário logado" é enviado no MVP):

- Machine UUID (`machine_uuid`) — obrigatório;
- Hostname (`hostname`) — obrigatório;
- Endereço IP atual (`ip`) — obrigatório;
- Endereço MAC (`mac`) — obrigatório, normalizado com `:`;
- Sistema Operacional (`os`) — obrigatório;
- Versão do sistema operacional (`version`) — obrigatório;
- Data e hora da coleta (`timestamp`) — **opcional**, pode ser NULL;

Futuramente poderão ser adicionadas novas informações (usuário logado, CPU, RAM, disco) sem alterar a arquitetura, mas hoje elas não fazem parte do body Pydantic.

---

# Persistência Local

O Heartbeat utilizará as informações armazenadas em:

C:\ProgramData\SyncLab\machine.json

Nenhuma alteração deverá ser realizada nesse arquivo durante a execução normal.

---

# Tratamento de Falhas

Caso a API esteja indisponível:

- O processo deverá registrar um log local.
- Nenhuma configuração deverá ser alterada.
- O Heartbeat deverá encerrar normalmente.
- Uma nova tentativa ocorrerá na próxima execução.

---

# Requisitos Não Funcionais

- O Heartbeat deverá executar em menos de 10 segundos.
- Não deverá consumir recursos continuamente.
- Não deverá manter conexões persistentes.
- Não deverá alterar configurações do sistema operacional.
- Não deverá executar Playbooks.

---

# Critérios de Aceite

CA-001

A máquina deverá conseguir informar seu endereço IP atualizado.

---

CA-002

O servidor deverá atualizar o inventário utilizando o Machine UUID.

---

CA-003

Mudanças de endereço IP não deverão criar novos registros.

---

CA-004

O Heartbeat deverá finalizar automaticamente após concluir o envio.

---

CA-005

Falhas de comunicação não deverão impedir futuras execuções.

---

CA-006

A repetição da Tarefa Agendada não deverá possuir prazo de expiração. Após 48 horas ligada e sem intervenção, a máquina deverá continuar reportando.

---

CA-007

A exclusão manual de uma das duas Tarefas Agendadas deverá ser reparada automaticamente pela outra, sem reexecutar o Bootstrap.

---

CA-008

A remoção do registro da máquina no servidor deverá ser recuperada automaticamente pelo próprio Heartbeat, preservando o mesmo Machine UUID e sem criar registro duplicado.