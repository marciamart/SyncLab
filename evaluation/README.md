# Avaliação do SyncLab (TCC)

Implementação do protocolo `spec/PROTOCOLO_AVALIACAO.md`. Neste ciclo são executados:

- **E1**: resolvedor de pacotes com LLM (acurácia, alucinação, recusa, consistência, tempo). Não usa VMs.
- **E2**: sincronização real em VMs Hyper-V (taxa de sucesso, tempo, escalabilidade com N = 1, 2, 3 e idempotência).

BASELINE manual e E3 (monitoramento) ficaram fora deste ciclo.

```
evaluation/
  config/     eval_config.json, tools_sync.json, resolver_benchmark.csv (+ .status)
  scripts/    check_env, env_metadata, prepare_playbook, e1_resolver, e2_sync, analyze
  results/raw/       dados brutos (CSV) e environment_<run_id>.json
  results/summary/   tabelas CSV, LaTeX, gráficos PDF, resumo.md
  results/notas_validade.md   ameaças à validade e incidentes
  tests/      pytest dos parsers e da análise
```

Todos os registros têm `run_id` (UUID), `experiment`, `repetition` e `timestamp_start`/`timestamp_end` (ISO 8601, UTC).
Os CSVs brutos usam vírgula como separador e ponto decimal (para pandas/R). As tabelas LaTeX saem com vírgula decimal.

## 0. Instalação (host Windows)

```powershell
cd evaluation
py -3 -m pip install -r requirements.txt
py -3 -m pytest tests -q          # parsers e análise, sem VMs
```

Os scripts leem o `.env` da raiz do projeto (chave da OpenAI, usuário admin).
Para a API, defina a senha se não for a do `.env`: `$env:EVAL_API_PASSWORD = "..."` (opcional: `$env:EVAL_API_USER`).

## 1. Modo de avaliação no backend

No `.env` da raiz:

```
SYNCLAB_EVAL_MODE=true
```

A flag só liga instrumentação (tokens do LLM, tempo de geração do playbook e o campo `metrics` em `GET /api/v1/sync/{id}`); com `false` o sistema se comporta como em produção.
Suba o servidor: `docker compose up -d --build` (API em `http://localhost:8000`, container `synclab-backend`).
Se usar o `docker-compose.lab.yml`, ajuste em `eval_config.json`: `"api_url": "http://localhost:8080"` e `"backend_container": "synclab"`.

## 2. Ambiente de VMs (Hyper-V)

> Passo a passo detalhado, com todos os comandos e soluções de problemas: [GUIA_TESTE_2.md](GUIA_TESTE_2.md).

1. Habilite o Hyper-V (PowerShell como Administrador) e reinicie:
   `Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V -All`
2. Crie um **switch virtual externo** (Gerenciador do Hyper-V → Gerenciador de Comutador Virtual) ligado à placa de rede física.
3. Crie as VMs `LAB-PC01`, `LAB-PC02`, `LAB-PC03` (Windows 11 Enterprise avaliação, 2 vCPU, 4 GB de RAM sugeridos), com **IP fixo** na rede do switch externo e hostname igual ao nome da VM.
4. Em cada VM, com o Windows recém-instalado, crie o checkpoint **`base-limpa`**.
5. Rode o `SyncLab-Setup.ps1` baixado do painel; quando a máquina aparecer online, crie o checkpoint **`pos-onboarding`**.
   - Use checkpoints **de produção** (`Set-VM -Name LAB-PC01 -CheckpointType Production`): ao restaurar, a VM volta desligada e dá boot limpo, com o relógio sincronizado pelo host.
   - Não apague o volume Docker `synclab-ssh`: o checkpoint guarda a chave pública do servidor; outra chave quebra o SSH.
6. Preencha `config/eval_config.json`: nomes, hostnames e IPs das VMs, e `ambiente.velocidade_internet_*` (meça com speedtest.net no host antes de cada bateria).

Os scripts controlam as VMs por `Restore-VMCheckpoint`, `Start-VM` e `Stop-VM -TurnOff`, e por isso precisam de **um terminal como Administrador**.
Sem Hyper-V detectado, ou com `"hypervisor": "manual"`, eles pausam, mostram a instrução e registram o horário da sua confirmação.

## 3. Verificação do ambiente

```powershell
cd evaluation\scripts
py -3 check_env.py
```

Para cada VM, confere: o container alcança a porta 22, a VM está online no painel (heartbeat) e tem internet (`community.chocolatey.org:443`, testado de dentro da VM via Ansible ad-hoc). Não prossiga com falhas.

Valores do heartbeat (para referência): o agente envia a cada **2 min** (`SyncLab-Agent.ps1`, `-IntervalMinutes 2`); a API considera offline após **15 min** sem heartbeat (`SYNCLAB_HEARTBEAT_OFFLINE_MINUTES`, padrão 15).

## 4. E1: resolvedor

**Um comando só:** dê dois cliques em `evaluation\teste_llm.bat` (ou rode `evaluation\teste_llm.bat` no terminal).

1. Na primeira vez, ele mostra o gabarito (respostas consideradas certas) e pergunta se está correto. Responda `s` para seguir; `n` encerra para você corrigir `config/resolver_benchmark.csv`. Não altere o gabarito depois de ver resultados.
2. O teste roda sozinho (34 nomes × 3 repetições × 2 condições = 204 consultas; algumas dezenas de minutos, centavos de dólar no gpt-4o-mini), mostrando cada resposta e o tempo restante.
3. No fim, a tabela de resultados aparece no terminal e as tabelas LaTeX, gráficos e planilhas ficam em `results/summary/`.

Ensaio rápido (1 nome por categoria, sem perguntar o gabarito): `evaluation\teste_llm.bat --dry-run`.
Se for interrompido, rode de novo: ele continua de onde parou.

O E1 importa o resolvedor do backend diretamente em vez de chamar a API: o endpoint não expõe tokens, não permite desligar a busca (ablação) e gravaria cada teste no playbook do usuário.
- `com_busca`: pipeline de produção completo (catálogo → busca → LLM → sandbox → reparo).
- `so_llm`: só o LLM, mesmo prompt com a seção de busca trocada por um aviso neutro; sem catálogo e sem sandbox.

A existência dos pacotes é checada no feed oficial do Chocolatey com cache em `results/raw/e1_existencia_cache.json`. O script é retomável: interrompido, basta rodar de novo.

## 5. E2: sincronização

1. Defina a lista final em `config/tools_sync.json` e ajuste o playbook do usuário admin:
   ```powershell
   py -3 prepare_playbook.py           # mostra diferenças
   py -3 prepare_playbook.py --apply   # adiciona/habilita/desabilita pela API e congela
   ```
   Confira no painel se cada ferramenta resolvida é a correta. O retrato do playbook vai para `results/raw/playbook_<fingerprint>.yml`; o E2 aborta se o playbook mudar no meio da bateria.
2. Ensaio rápido (VMs já ligadas, sem checkpoints; grava em `*_ensaio.csv`):
   `py -3 e2_sync.py --cenarios 1 --reps 1 --sem-restaurar`
3. Bateria (terminal como Administrador):
   `py -3 e2_sync.py`

Cada repetição: restaura `pos-onboarding` nas N VMs (e desliga as demais), espera um heartbeat **novo** de cada uma, dispara a rodada de teste (`POST /api/v1/test-runs`), aguarda o fim, coleta logs/métricas e, **sem restaurar**, executa a reexecução (idempotência).

**Duração:** 3 cenários × 5 repetições × 2 execuções = 30 rodadas. Com ~10 ferramentas a primeira execução leva dezenas de minutos, e a bateria pode passar de 10 h. Reduza `repeticoes`/`cenarios_n_vms` no config se precisar, e registre a decisão em `notas_validade.md`. O script é retomável: pares (N, repetição) completos são pulados; um par interrompido é descartado e refeito.

Saídas: `e2_sync_runs.csv` (uma rodada por linha: `tempo_total_s` = makespan, `tempo_geracao_playbook_s`, `hosts_ok`/`hosts_falha`, somas do PLAY RECAP, contagem por ferramenta, indicadores de idempotência) e `e2_sync_tasks.csv` (status Ansible e da validação final por ferramenta e host).

## 6. Análise

```powershell
py -3 analyze.py            # bateria  -> results/summary/
py -3 analyze.py --ensaio   # arquivos de ensaio -> results/summary/ensaio/
```

Gera:
- CSVs agregados (`e1_metricas.csv`, `e2_tempo_por_cenario.csv`, `e2_sucesso_por_ferramenta.csv`, `e2_sucesso_por_maquina.csv`, `e2_idempotencia.csv`, `e2_falhas.csv`);
- LaTeX (`\usepackage{booktabs}`): `e1_resolvedor.tex`, `e2_tempo.tex`, `e2_sucesso_ferramenta.tex`, `e2_sucesso_maquina.tex`, `e2_idempotencia.tex` — inclua com `\input{...}`;
- PDFs: `e2_escalabilidade.pdf` (tempo × N com barras de erro), `e1_acuracia_alucinacao.pdf`, `e2_tempo_por_ferramenta.pdf`;
- `resumo.md` com os números principais, sem interpretação.

## Definições das métricas

| Métrica | Definição |
|---|---|
| Acurácia (E1) | respostas corretas / total |
| Alucinação (E1) | pacotes retornados inexistentes no repositório / respostas com pacote (existência desconhecida fica fora) |
| Recusa correta (E1) | recusas / respostas na categoria `inexistente` |
| Consistência (E1) | ferramentas com a mesma resposta nas 3 repetições / ferramentas |
| Taxa de sucesso (E2) | ferramentas encontradas pela validação final / instalações tentadas (primeira execução) |
| Tempo total (E2) | fim do último host − início do primeiro host da rodada |
| Idempotência (E2) | reexecuções com `changed = 0` e `failed = 0` no PLAY RECAP (protocolo) + reexecuções com todas as ferramentas "já instaladas" (complementar) |

Veja `results/notas_validade.md` antes de escrever: lá estão as limitações conhecidas destas métricas.
