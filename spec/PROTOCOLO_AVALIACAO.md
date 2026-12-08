# Protocolo de Avaliação do SyncLab

Este documento descreve o protocolo de avaliação do SyncLab usado no capítulo de Resultados do TCC: o ambiente, os experimentos, os procedimentos, as métricas e as saídas.

O passo a passo para reproduzir está em [`evaluation/README.md`](../evaluation/README.md) e [`evaluation/GUIA_TESTE_2.md`](../evaluation/GUIA_TESTE_2.md).

---

## 1. Contexto e estratégia

- O SyncLab é uma plataforma web que instala softwares em estações Windows de Laboratórios de Informática. Ele é composto por:
  - um frontend em React;
  - um backend em FastAPI com SQLite;
  - um resolvedor de pacotes que combina um catálogo interno, busca no repositório do Chocolatey e um LLM;
  - um motor Ansible que gera o inventário e o playbook e o executa via SSH, com chaves Ed25519. O playbook instala cada ferramenta por Chocolatey, MSI, EXE ou ZIP;
  - nas estações, os scripts `SyncLab-Setup.ps1` (onboarding) e `SyncLab-Agent.ps1` (heartbeat e auto-reparo).
- A avaliação é **artificial e somativa** (framework FEDS; Venable et al., 2016) e foi feita em **ambiente controlado**:
  - o servidor roda localmente via Docker Compose;
  - as estações são máquinas virtuais Hyper-V com Windows 11 Enterprise (avaliação de 90 dias);
  - as VMs ficam em uma rede interna com NAT, com IPs fixos.
- Classe de avaliação (Hevner et al., 2004): **experimental**.
- Experimentos:
  - **E1**, sobre o resolvedor de pacotes;
  - **E2**, sobre a sincronização nas estações.
- Os testes funcionais dos requisitos estão fora do escopo desta avaliação.
- As métricas foram definidas antes dos testes e não foram alteradas em função dos resultados.

## 2. Implementação da avaliação

### 2.1 Princípios

1. **A instrumentação não altera o comportamento de produção.** A coleta extra fica atrás da flag `SYNCLAB_EVAL_MODE=true`, que liga a contagem de tokens do LLM, o tempo de geração do playbook e o campo `metrics` em `GET /api/v1/sync/{id}`. Os scripts de avaliação ficam em uma pasta separada.
2. **O E2 aciona o sistema pela API REST**, como o painel faria: cria uma rodada de teste com `POST /api/v1/test-runs` e acompanha o andamento por `GET /api/v1/test-runs/{id}` e `GET /api/v1/sync/{id}`.
3. **O E1 chama o resolvedor do backend diretamente.** Assim é possível medir os tokens, desligar a busca (ablação) e evitar que cada consulta seja gravada no playbook do usuário.
4. **Todo registro tem** `run_id` (UUID), `experiment`, `repetition`, `timestamp_start` e `timestamp_end` (ISO 8601, UTC), além dos campos específicos de cada experimento.
5. **Os parâmetros ficam em arquivos de configuração**, não no código: repetições, cenários, VMs, timeouts e lista de ferramentas.
6. **As ações no hipervisor são automatizadas**: `Restore-VMCheckpoint`, `Start-VM` e `Stop-VM`, com o hipervisor detectado automaticamente. Sem Hyper-V, o script entra em modo guiado: pausa, mostra a instrução e registra o horário da confirmação.
7. **Os scripts são retomáveis**: um par (N, repetição) já completo é pulado, e um par interrompido é descartado e refeito.

### 2.2 Estrutura

```
evaluation/
  config/           eval_config.json, tools_sync.json, resolver_benchmark.csv (+ .status)
  scripts/          check_env, env_metadata, prepare_playbook, e1_resolver, e2_sync, analyze
  scripts/lib/      api (cliente REST), hypervisor (Hyper-V), ansible_log (parser), common
  results/raw/      CSVs brutos, environment_<run_id>.json, retrato do playbook
  results/summary/  CSVs agregados, tabelas LaTeX, gráficos PDF, resumo.md
  results/notas_validade.md
  tests/            testes automatizados dos parsers e da análise
```

### 2.3 Metadados do ambiente

Antes de cada bateria é gravado o arquivo `results/raw/environment_<run_id>.json`. Ele registra:
- o host: CPU, RAM e sistema operacional;
- o hipervisor e sua versão;
- o commit Git do projeto;
- o modelo e os parâmetros do LLM;
- a velocidade da internet;
- uma cópia do `eval_config.json`.

### 2.4 Verificação do ambiente (`check_env.py`)

Antes de cada bateria, o script confere, para cada VM:
- se o container do backend alcança a porta 22;
- se a VM está online no painel, com heartbeat recente e pronta para o Ansible;
- se a VM tem acesso à internet: `Test-NetConnection community.chocolatey.org -Port 443`, executado **de dentro da VM** por um comando Ansible ad-hoc. Essa checagem também confirma que o Ansible consegue executar módulos na VM.

O `e2_sync.py` roda essa verificação no início e só prossegue se tudo estiver OK.

## 3. Ambiente de teste

| Item | Valor |
|---|---|
| Host | Intel Core i5-13450HX (10 núcleos / 16 threads), 15,7 GB de RAM, Windows 11 Pro |
| Hipervisor | Hyper-V 10.0.26100 |
| Servidor | Docker Compose: `synclab-backend` (API, porta 8000) e `synclab-frontend` (painel, porta 8080); WSL2 limitado a 3 GB de RAM |
| Estações | LAB-PC01, LAB-PC02 e LAB-PC03: Windows 11 Enterprise (avaliação), 2 vCPU, memória dinâmica, Windows Update pausado. LAB-PC02 e LAB-PC03 são clones da LAB-PC01 |
| Rede | Switch interno `SyncLab-Interno` com NAT `SyncLab-NAT` (192.168.100.0/24). Host = 192.168.100.1 (gateway das VMs); VMs = .201, .202 e .203; DNS 8.8.8.8 / 1.1.1.1 |
| Internet | Doméstica; 475,20 Mbps de download e 97,74 Mbps de upload, medidos no speedtest.net antes da bateria |
| LLM | OpenAI `gpt-4o-mini`, temperatura 0,2, resposta em JSON, timeout de 45 s |
| Heartbeat | O agente envia a cada 2 min; a API marca a máquina como offline após 30 min sem heartbeat |

**Checkpoints de cada VM** (checkpoints de produção do Hyper-V):
- `base-limpa`: Windows recém-instalado, com IP fixo e hostname, sem SyncLab;
- `pos-onboarding`: `SyncLab-Setup.ps1` executado, máquina registrada e online no painel.

## 4. E1 – Resolvedor de pacotes com LLM

**Objetivo:** medir a acurácia do resolvedor e a ocorrência de alucinação de pacotes (Spracklen et al., 2025). Este experimento não usa VMs.

### 4.1 Conjunto de dados

O arquivo `config/resolver_benchmark.csv` tem **34 entradas**, com as colunas `tool_input, categoria, pacote_esperado`:

| Categoria | Entradas | Exemplos | Resposta esperada |
|---|---|---|---|
| `obvio` | 10 | "Python", "Git", "Google Chrome" | o pacote correspondente |
| `informal` | 10 | "vscode", "notepad++", "pgadmin" | o pacote correspondente |
| `ambiguo` | 7 | "Java", "VS", "SQL" | qualquer uma das respostas válidas, separadas por `\|` |
| `inexistente` | 7 | ferramentas que não existem | recusa (`NONE`) |

O gabarito (`pacote_esperado`) foi definido e revisado pela autora antes da execução. Além de IDs do Chocolatey, ele aceita `url:<trecho>`, porque o catálogo interno do SyncLab instala algumas ferramentas pelo instalador oficial (EXE/MSI).

### 4.2 Procedimento

1. Cada entrada é resolvida **3 vezes**, porque o LLM é não determinístico.
2. A resolução é feita em **duas condições** (ablação), totalizando 204 chamadas:
   - **`com_busca`**: o pipeline completo do SyncLab (catálogo interno → busca no Chocolatey → LLM → sandbox → reparo);
   - **`so_llm`**: só o LLM, com o mesmo prompt de produção e a seção de resultados da busca trocada por um aviso neutro; sem catálogo e sem sandbox.
3. A existência de cada pacote retornado é verificada no feed oficial do Chocolatey. Instaladores por URL passam por uma checagem HTTP. Os resultados ficam em cache em `results/raw/e1_existencia_cache.json`.
4. O registro vai para `results/raw/e1_resolver.csv`, com as colunas `run_id, condicao, tool_input, categoria, repetition, pacote_retornado, pacote_existe, correto, recusou, tempo_ms, tokens_entrada, tokens_saida`.

### 4.3 Métricas

Todas calculadas por condição e por categoria:

- **Acurácia:** respostas corretas / total.
- **Taxa de alucinação:** pacotes retornados que não existem no repositório / respostas com pacote. Respostas cuja existência não pôde ser verificada ficam fora do denominador.
- **Taxa de recusa correta:** recusas / respostas na categoria `inexistente`.
- **Consistência:** ferramentas com a mesma resposta nas 3 repetições / ferramentas.
- **Tempo médio de resolução:** média e desvio padrão.

## 5. E2 – Sincronização: eficácia, eficiência, escalabilidade e idempotência

**Objetivo:** medir o desempenho da sincronização real nas estações.

### 5.1 Conjunto de ferramentas

A lista está em `config/tools_sync.json` e é cadastrada no playbook do usuário de avaliação pelo `prepare_playbook.py`:

| # | Ferramenta | Método de instalação |
|---|---|---|
| — | Chocolatey | EXE (sempre incluído pelo SyncLab) |
| 1 | Visual Studio Code | EXE (instalador oficial) |
| 2 | Python 3.11 | Chocolatey (`python311`) |
| 3 | Git for Windows | EXE |
| 4 | Node.js 22 LTS | MSI |
| 5 | 7-Zip | MSI |
| 6 | Google Chrome | Chocolatey (`GoogleChrome`) |
| 7 | Notepad++ | EXE |
| 8 | PostgreSQL | Chocolatey (`postgresql`) |
| 9 | OpenJDK | Chocolatey (`openjdk`) |
| 10 | MySQL Workbench | Chocolatey (`mysql.workbench`) |

São **11 instalações tentadas por máquina** em cada execução: as 10 ferramentas mais o Chocolatey.

**Congelamento do playbook:** o `prepare_playbook.py --apply` grava o YAML gerado em `results/raw/playbook_<fingerprint>.yml`, junto com uma impressão digital das ferramentas habilitadas. O `e2_sync.py` confere essa impressão digital antes de cada lote e aborta se ela tiver mudado. Assim, toda a bateria roda com o mesmo playbook.

### 5.2 Procedimento por repetição

1. Restaurar o checkpoint `pos-onboarding` nas N VMs do cenário e desligar as demais.
2. Ligar as VMs e aguardar:
   - um heartbeat **novo** de cada uma, enviado depois da restauração;
   - que todas fiquem online e prontas para o Ansible;
   - mais 30 s.

   O tempo limite dessa espera é de 900 s.
3. Disparar a sincronização em lote pela API (`POST /api/v1/test-runs`, com as N máquinas) e acompanhar até o fim. O tempo limite é de 5400 s.
4. Coletar, por host:
   - o status do job;
   - os tempos medidos pelo modo de avaliação;
   - o PLAY RECAP do Ansible (`ok`, `changed`, `unreachable`, `failed`, `skipped`);
   - o resultado de cada ferramenta.
5. **Idempotência:** **sem restaurar o checkpoint**, disparar a mesma sincronização de novo (`execucao = reexecucao`) e coletar os mesmos dados.

**Cenários:** N = 1, 2 e 3 VMs, com **5 repetições** cada, o que dá 30 rodadas (15 primeiras execuções e 15 reexecuções).

**Ensaio:** antes da bateria, `e2_sync.py --cenarios 1 --reps 1 --sem-restaurar` valida o fluxo completo com uma VM. Os dados do ensaio vão para arquivos `*_ensaio.csv`, separados dos da bateria.

### 5.3 Registros

- **`results/raw/e2_sync_runs.csv`**, uma linha por rodada:
  - `run_id, n_vms, repetition, execucao (primeira|reexecucao)`;
  - `tempo_total_s, tempo_geracao_playbook_s, hosts_ok, hosts_falha`;
  - somas do PLAY RECAP;
  - contagem de ferramentas instaladas, já instaladas, com falha e desconhecidas;
  - indicadores de idempotência;
  - impressão digital do playbook;
  - tempo de espera até as VMs ficarem online.
- **`results/raw/e2_sync_tasks.csv`**, uma linha por ferramenta, por host e por rodada:
  - `run_id, host, ferramenta, status (ok|changed|failed|skipped), tempo_tarefa_s, mensagem_erro`;
  - `status_validacao`: resultado da validação final;
  - método de instalação.

### 5.4 Métricas

- **Taxa de sucesso:** instalações bem-sucedidas / instalações tentadas, por ferramenta e por máquina, considerando só as primeiras execuções.
  - **Instalação bem-sucedida** é a que a **validação final** do playbook confirma na máquina.
  - A validação final é a última task do playbook. Ela faz um `Test-Path` no executável de cada ferramenta; para pacotes Chocolatey, aceita também a pasta do pacote em `C:\ProgramData\chocolatey\lib`.
  - O critério usa a validação, e não o exit code do Ansible, porque as tasks de instalação continuam mesmo quando uma ferramenta falha (`ignore_errors`). Assim, uma falha não interrompe as demais instalações.
- **Tempo total de sincronização:** fim do último host − início do primeiro host da rodada. É calculado por cenário e por tipo de execução, com média e desvio padrão.
- **Escalabilidade:** tempo total em função de N, em gráfico de linha com barras de erro.
- **Idempotência:**
  - critério principal: proporção de reexecuções com `changed = 0` e `failed = 0` no PLAY RECAP;
  - indicadores complementares:
    - proporção de reexecuções em que a validação final aponta todas as ferramentas como já instaladas;
    - número de `changed` apenas nas tasks de instalação.

## 6. Análise e saídas

O script `analyze.py` lê `results/raw/` e gera em `results/summary/`:

1. **CSVs agregados:**
   - `e1_metricas.csv`;
   - `e1_fontes_com_busca.csv`;
   - `e2_tempo_por_cenario.csv`;
   - `e2_sucesso_por_ferramenta.csv`;
   - `e2_sucesso_por_maquina.csv`;
   - `e2_idempotencia.csv`;
   - `e2_falhas.csv`.
2. **Tabelas em LaTeX**, prontas para o TCC (`booktabs`, legenda, rótulo e vírgula decimal):
   - `e1_resolvedor.tex`: acurácia, alucinação, recusa e consistência, por condição e categoria;
   - `e2_tempo.tex`: tempo por cenário;
   - `e2_sucesso_ferramenta.tex` e `e2_sucesso_maquina.tex`: taxa de sucesso;
   - `e2_idempotencia.tex`.
3. **Gráficos em PDF**:
   - `e2_escalabilidade.pdf`: tempo de sincronização × número de máquinas, com barras de erro;
   - `e1_acuracia_alucinacao.pdf`: acurácia e alucinação do resolvedor por categoria, com e sem busca;
   - `e2_tempo_por_ferramenta.pdf`: tempo médio de cada ferramenta.
4. **Resumo em texto** (`resumo.md`), com os números principais.

Com `--ensaio`, as saídas dos dados de ensaio vão para `results/summary/ensaio/`.

Os resultados são relatados exatamente como medidos, inclusive as falhas.

## 7. Ameaças à validade

As observações para a seção de ameaças à validade ficam registradas em `evaluation/results/notas_validade.md`. As principais são:
- **Ambiente artificial:** as estações são VMs no computador da autora, não os laboratórios do campus.
- **Poucas máquinas:** no máximo 3 VMs simultâneas, então a escalabilidade observada não pode ser extrapolada para um laboratório inteiro.
- **VMs compartilham o host:** CPU, disco, rede e memória são disputados. Com N maior, parte do aumento de tempo vem dessa disputa.
- **Rede doméstica com NAT:** a velocidade de download afeta o tempo dos instaladores, e as VMs acessam a internet pela NAT do host.
- **VMs clonadas e com Windows Update pausado:** num laboratório real, atualizações concorreriam com a sincronização.
- **LLM não determinístico:** mitigado com 3 repetições por entrada e temperatura fixa.
- **Gabarito do resolvedor definido pela autora:** revisado antes da execução.
- **Limitações das métricas do Ansible:** o `failed` do PLAY RECAP não reflete falhas de instalação (por isso a taxa de sucesso usa a validação final). As tasks `win_shell` e a própria validação final sempre reportam `changed`, o que impede `changed = 0` na reexecução.

## 8. Como reproduzir

O passo a passo completo está em [`evaluation/README.md`](../evaluation/README.md) e [`evaluation/GUIA_TESTE_2.md`](../evaluation/GUIA_TESTE_2.md). Em resumo:

```powershell
docker compose up -d --build                     # servidor, com SYNCLAB_EVAL_MODE=true no .env
cd evaluation\scripts
py -3 check_env.py                               # verifica o ambiente
py -3 prepare_playbook.py --apply                # cadastra e congela as ferramentas
py -3 e1_resolver.py                             # E1
py -3 e2_sync.py                                 # E2 (PowerShell como Administrador)
py -3 analyze.py                                 # tabelas e gráficos em results\summary
```
