# Protocolo de Avaliação do SyncLab — versão 1 (planejada, antes dos testes)

> Cópia fiel do protocolo como foi definido antes das execuções. A versão executada, com os desvios documentados, está em `PROTOCOLO_AVALIACAO.md`.

Este documento descreve o protocolo de avaliação do SyncLab, a ser usado no capítulo de Resultados do TCC. Ele serve de especificação para implementar os scripts de experimento, coleta e análise.

**Leia todo o documento antes de começar.** Primeiro, inspecione o código existente, em especial a modificação que já coleta métricas da aplicação. Reaproveite o que já existe e só crie o que faltar. Antes de implementar, apresente um plano curto mostrando o que será reaproveitado e o que será criado.

---

## 1. Contexto e estratégia

- O SyncLab é uma plataforma web que instala softwares em estações Windows de Laboratórios de Informática. Ele é composto por:
  - um frontend em React;
  - um backend em FastAPI com SQLite;
  - um resolvedor de pacotes que combina busca em repositórios com LLM;
  - um motor Ansible que gera o inventário e o playbook (Chocolatey) e executa via SSH com chaves Ed25519;
  - nas estações, os scripts `SyncLab-Setup.ps1` (onboarding) e `SyncLab-Agent.ps1`, que fazem o heartbeat e o auto-reparo.
- Não foi possível testar com deploy nos laboratórios do campus. A avaliação será **artificial e somativa** (framework FEDS, Venable et al., 2016), em **ambiente controlado**:
  - o servidor roda localmente via Docker Compose;
  - as estações são máquinas virtuais Windows 11 Enterprise (avaliação de 90 dias), em VirtualBox ou Hyper-V;
  - a rede é em modo bridge (no Hyper-V, switch virtual externo), com IPs fixos.
- Classes de avaliação usadas (Hevner et al., 2004): **experimental** (experimentos controlados), **teste** e **descritiva** (cenários).
- Os testes funcionais dos requisitos estão **fora do escopo** desta avaliação.
- **As métricas abaixo foram definidas antes dos testes e não devem ser alteradas em função dos resultados.**

## 2. Regras gerais para a implementação

1. **Não alterar o comportamento de produção.** Toda instrumentação extra deve ficar atrás de uma flag de configuração, por exemplo `SYNCLAB_EVAL_MODE=true`, ou em scripts separados.
2. Colocar tudo o que for de avaliação em uma pasta própria, por exemplo `evaluation/`:
   - `evaluation/config/`: listas de ferramentas, gabarito e parâmetros;
   - `evaluation/scripts/`: scripts de execução dos experimentos;
   - `evaluation/results/raw/`: dados brutos, em CSV, um arquivo por experimento;
   - `evaluation/results/summary/`: tabelas agregadas, gráficos e tabelas em LaTeX;
   - `evaluation/README.md`: como reproduzir cada experimento.
3. Os scripts devem acionar o sistema **pela API REST existente**, sempre que possível, simulando o uso real pelo painel.
4. Todo registro deve ter:
   - `run_id` (UUID);
   - `experiment` (E1–E3 ou BASELINE);
   - `repetition`;
   - `timestamp_start` e `timestamp_end` (ISO 8601, UTC);
   - os campos específicos de cada experimento.
5. Antes de cada bateria, salvar um arquivo de metadados do ambiente, `evaluation/results/raw/environment_<run_id>.json`, com:
   - CPU e RAM do host e sistema operacional do host;
   - hipervisor e versão;
   - número de VMs e recursos de cada uma (vCPU, RAM);
   - versão do Windows das VMs;
   - commit Git do projeto;
   - modelo de LLM usado e seus parâmetros (temperatura etc.);
   - velocidade da internet, informada manualmente ou medida.
6. Os experimentos devem ser **repetíveis**. Os parâmetros (número de repetições, lista de ferramentas, quantidade de VMs) ficam em arquivo de configuração, não fixos no código.
7. Passos que dependem de ação humana, como restaurar um snapshot, desligar uma VM ou cronometrar a instalação manual, devem ser:
   - **automatizados** quando for simples. Snapshots podem ser restaurados por `VBoxManage snapshot <vm> restore <nome>` no VirtualBox ou por `Restore-VMCheckpoint` no Hyper-V. Detecte qual hipervisor está configurado;
   - **ou guiados**: o script pausa, mostra a instrução e espera confirmação, e registra o horário exato da ação.

## 3. Ambiente de teste

- **VMs:** de 1 a 3 VMs Windows 11 (LAB-PC01, LAB-PC02, LAB-PC03), cada uma com dois snapshots:
  - `base-limpa`: Windows recém-instalado, sem SyncLab;
  - `pos-onboarding`: `SyncLab-Setup.ps1` já executado, máquina registrada e online no painel.
- **Conjunto de ferramentas de teste (sincronização):** de 8 a 10 ferramentas comuns em disciplinas, definidas em `evaluation/config/tools_sync.json`. Sugestão: vscode, python, git, nodejs, 7zip, googlechrome, notepadplusplus, postgresql, openjdk, mysql-workbench. Quem define a lista final é a autora.
- **Verificação de conectividade antes de qualquer experimento:** criar um script `evaluation/scripts/check_env.*` que confirme:
  - o container do backend alcança a porta 22 de cada VM;
  - cada VM está online no painel, ou seja, a API alcança e recebe heartbeat;
  - as VMs têm acesso à internet (necessário para o Chocolatey).

---

## 4. Experimentos

### E1 – Avaliação do resolvedor de pacotes com LLM (classe: experimental)

**Objetivo:** medir a acurácia do resolvedor e a ocorrência de alucinação de pacotes (Spracklen et al., 2025). Este experimento **não precisa de VMs**.

**Conjunto de dados:** criar `evaluation/config/resolver_benchmark.csv` com cerca de 30 entradas. Colunas: `tool_input, categoria, pacote_esperado`.
- **categoria `obvio`:** nomes canônicos, como "Python", "Git" e "Google Chrome";
- **categoria `informal`:** apelidos ou grafias livres, como "vscode", "notepad++" e "pgadmin";
- **categoria `ambiguo`:** nomes com mais de uma interpretação, como "Java", "VS" e "SQL". Em `pacote_esperado`, aceitar uma lista de respostas válidas separadas por `|`;
- **categoria `inexistente`:** ferramentas que não existem. O esperado é o sistema recusar ou não encontrar, com `pacote_esperado = NONE`.

Gere uma proposta de lista, mas **o gabarito (`pacote_esperado`) é definido e revisado manualmente pela autora antes da execução.** Marque o arquivo como pendente de revisão até ela confirmar.

**Procedimento:**
1. Para cada `tool_input`, chamar o resolvedor **3 vezes**, porque o LLM é não determinístico.
2. Para cada chamada, verificar se o pacote retornado **existe** no repositório comunitário do Chocolatey, consultando o repositório ou usando `choco search <id> --exact` em uma VM. Guardar em cache para não repetir consultas.
3. **Ablação (se viável):** executar o benchmark em duas condições:
   - `com_busca`: o pipeline normal, com busca no repositório e LLM;
   - `so_llm`: o LLM sozinho, sem a etapa de busca e validação.

   Se o código não permitir desativar a busca, adicionar uma flag **apenas para o modo de avaliação**.
4. Registrar em `results/raw/e1_resolver.csv` as colunas: `run_id, condicao, tool_input, categoria, repetition, pacote_retornado, pacote_existe (bool), correto (bool), recusou (bool), tempo_ms, tokens_entrada, tokens_saida` (os tokens, se disponíveis).

**Métricas (por condição e por categoria):**
- **Acurácia:** respostas corretas / total;
- **Taxa de alucinação:** pacotes retornados que não existem no repositório / respostas com pacote;
- **Taxa de recusa correta** na categoria `inexistente`;
- **Consistência:** proporção de ferramentas com a mesma resposta nas 3 repetições;
- **Tempo médio de resolução** (média e desvio padrão).

### E2 – Sincronização: eficácia, eficiência, escalabilidade e idempotência (classe: experimental)

**Objetivo:** medir o desempenho da sincronização real nas VMs.

**Procedimento por repetição:**
1. Restaurar o snapshot `pos-onboarding` nas N VMs do cenário, ligá-las e aguardar que todas fiquem online no painel.
2. Disparar, via API, a sincronização em lote com as ferramentas de `tools_sync.json`.
3. Coletar as métricas da execução, aproveitando a instrumentação existente, e o resultado do Ansible por host e por tarefa. Usar as estatísticas do ansible-runner: `ok`, `changed`, `failed`, `unreachable`.
4. **Idempotência:** **sem restaurar o snapshot**, disparar a mesma sincronização de novo e registrar os mesmos dados. O esperado é `changed = 0` e `failed = 0`.

**Cenários:** N = 1, 2 e 3 VMs (ou o máximo que o host suportar), com **5 repetições** por cenário.

**Registros:**
- `results/raw/e2_sync_runs.csv`: `run_id, n_vms, repetition, execucao (primeira|reexecucao), tempo_total_s, tempo_geracao_playbook_s, hosts_ok, hosts_falha`;
- `results/raw/e2_sync_tasks.csv`: `run_id, host, ferramenta, status (ok|changed|failed|skipped), tempo_tarefa_s, mensagem_erro`.

**Métricas:**
- **Taxa de sucesso:** instalações bem-sucedidas / instalações tentadas, por ferramenta e por máquina;
- **Tempo total de sincronização** por cenário (média e desvio padrão);
- **Escalabilidade:** tempo total em função de N, com gráfico de linha e barras de erro;
- **Idempotência:** proporção de reexecuções com `changed = 0` e `failed = 0`.

### BASELINE – Instalação manual (comparação de eficiência)

**Objetivo:** ter uma linha de base para comparar com o E2.

**Procedimento (manual, guiado por script):**
1. Restaurar o snapshot `base-limpa` em uma VM.
2. A autora instala manualmente as mesmas ferramentas de `tools_sync.json`, baixando e executando os instaladores oficiais, como faria um técnico.
3. O script registra o início e o fim de cada ferramenta conforme a autora confirma.
4. Fazer pelo menos 1 execução completa, de preferência 2.

**Registro:** `results/raw/baseline_manual.csv`, com as colunas `run_id, ferramenta, tempo_s, observacao`.

**Comparação:** tempo manual de 1 máquina × tempo do SyncLab com 1 máquina. Projetar o tempo manual para N máquinas como N × tempo de 1 máquina, **deixando explícito que é uma estimativa.**

### E3 – Monitoramento e auto-reparo (classes: teste e descritiva por cenários)

**Objetivo:** verificar o heartbeat como mecanismo de disponibilidade e o auto-reparo do agente.

**Antes de começar:** documentar no README da avaliação o intervalo de heartbeat e o tempo limite para marcar uma máquina como offline, conforme configurados no código. Esses valores definem o tempo de detecção esperado.

**Cenários (5 repetições cada):**
- **C1 – Máquina desligada:**
  - registrar `t0` ao desligar a VM. A ação é feita pelo script, via hipervisor;
  - consultar a API a cada 1 s até o status mudar para offline e registrar `t1`;
  - métrica: tempo de detecção = `t1 − t0`.
- **C2 – Máquina religada:**
  - ligar a VM e registrar `t0`;
  - consultar até o status voltar a online e registrar `t1`;
  - métrica: tempo de retorno.
- **C3 – Agente interrompido (auto-reparo):**
  - encerrar o processo do agente na VM, por exemplo pela tarefa agendada ou pelo processo do PowerShell, e registrar `t0`. Pode ser feito via SSH ou de forma guiada;
  - registrar `t1` quando os heartbeats forem retomados;
  - métricas: se houve recuperação (sim/não) e o tempo de recuperação.

**Registro:** `results/raw/e3_monitoring.csv`, com as colunas `run_id, cenario, host, repetition, t0, t1, delta_s, recuperou (bool), observacao`.

---

## 5. Análise e saídas

Criar `evaluation/scripts/analyze.py`, que lê `results/raw/` e gera em `results/summary/`:
1. **Tabelas agregadas em CSV**, com média, desvio padrão, mínimo e máximo quando aplicável.
2. **Tabelas em LaTeX**, prontas para o TCC: usar `booktabs`, com legenda e rótulo, e números com vírgula decimal (padrão brasileiro). São elas:
   - E1: acurácia, alucinação, recusa e consistência, por condição e categoria;
   - E2: taxa de sucesso, tempo por cenário e idempotência;
   - BASELINE × SyncLab;
   - E3: tempos de detecção, retorno e recuperação.
3. **Gráficos em PDF** (vetorial, para o LaTeX):
   - tempo de sincronização × número de máquinas, com barras de erro;
   - comparação manual × SyncLab;
   - acurácia e alucinação do resolvedor por categoria, com e sem busca.
4. Um resumo em texto (`results/summary/resumo.md`) com os números principais, para apoiar a escrita.

Não interpretar nem "melhorar" os resultados. Relatar exatamente o que foi medido, inclusive as falhas.

## 6. Ameaças à validade (registrar durante os testes)

Manter em `evaluation/results/notas_validade.md` as observações que vão para a seção de ameaças à validade:
- o ambiente é artificial (VMs no computador da autora), e não os laboratórios do campus;
- o número de máquinas é pequeno;
- a rede e a internet são domésticas, e a velocidade de download afeta o tempo do Chocolatey;
- o LLM é não determinístico (mitigado com repetições);
- o gabarito do resolvedor foi definido pela autora;
- a baseline manual foi executada pela própria autora;
- registrar também qualquer incidente ou falha durante as execuções.

## 7. Ordem sugerida de implementação

1. Inspecionar o código e a instrumentação de métricas existente e apresentar o plano.
2. Implementar a estrutura `evaluation/`, os metadados do ambiente e o `check_env`.
3. Implementar o E1, que não depende de VMs e pode rodar primeiro.
4. Implementar o E2 e a idempotência, com controle de snapshots.
5. Implementar o E3 e o script guiado do BASELINE.
6. Implementar o `analyze.py` e as saídas para o TCC.
7. Escrever o `evaluation/README.md` com o passo a passo de reprodução.
