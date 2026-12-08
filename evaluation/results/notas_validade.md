# Notas para a seção de ameaças à validade

Registrar aqui, durante os testes, tudo o que vai para "Ameaças à validade".
Os scripts anexam incidentes automaticamente ao fim deste arquivo.

## Ameaças conhecidas antes dos testes

- **Ambiente artificial.** As estações são VMs Windows 11 Enterprise (avaliação) no computador da autora (Hyper-V), não os laboratórios do campus.
- **Poucas máquinas.** No máximo 3 VMs simultâneas; a escalabilidade observada não pode ser extrapolada para um laboratório inteiro.
- **Rede e internet domésticas.** A velocidade de download domina o tempo do Chocolatey e dos instaladores; a velocidade informada está nos arquivos `environment_*.json`.
- **VMs compartilham o mesmo host.** CPU, disco e rede do host são disputados pelas VMs; com N maior, parte do aumento de tempo vem dessa disputa e não do SyncLab.
- **LLM não determinístico** (mitigado com 3 repetições por entrada; temperatura 0,2 fixa no código).
- **Gabarito do resolvedor definido pela autora** (revisado antes da execução, sem alterações depois).
- **Gabarito aceita instaladores por URL oficial** (`url:` no `resolver_benchmark.csv`), porque o catálogo interno do SyncLab instala Python, Git, Node.js, VS Code, 7-Zip, Docker, Notepad++ e IntelliJ por EXE/MSI oficial e não pelo Chocolatey.
- **Ablação `so_llm`.** Usa o mesmo prompt de produção, trocando apenas a seção de resultados da busca por um aviso neutro ("busca desativada; use seu conhecimento; se não reconhecer, devolva lista vazia"). O texto padrão para busca vazia instrui a NÃO usar Chocolatey e distorceria a comparação. Sem catálogo interno e sem sandbox.
- **Condição `com_busca` inclui o catálogo interno** (`known_tools`): entradas conhecidas são resolvidas sem LLM (ver `e1_fontes_com_busca.csv`). Isso mede o pipeline real, não o LLM isolado.
- **Existência dos pacotes** verificada no feed OData oficial do Chocolatey (o mesmo usado pelo sandbox) e, para URLs, pela mesma checagem HTTP do sandbox. Falhas de rede deixam `pacote_existe` vazio e ficam fora do denominador da alucinação.
- **Idempotência pelo PLAY RECAP.** O playbook gerado usa `win_shell` sem `changed_when`; a própria task de validação final sempre reporta `changed`. Por isso `changed = 0` é inatingível por construção. O critério do protocolo é relatado como medido; como indicador complementar, registra-se se a validação final aponta todas as ferramentas como já instaladas (`idempotente_ferramentas`) e o `changed` só das tasks de instalação (`changed_tarefas_instalacao`).
- **`failed` no PLAY RECAP subestima falhas.** As tasks de instalação têm `ignore_errors`/`failed_when: false`; o sucesso de cada ferramenta vem da validação final (`Test-Path` na máquina), não do RECAP.
- **Relógio das VMs.** O `last_seen` é o horário enviado pelo agente (relógio da VM). Após restaurar um checkpoint o relógio pode estar atrasado até a sincronização de horário do Windows; o E2 espera um heartbeat novo e a máquina online antes de sincronizar.
- **Tempo de geração do playbook** inclui leitura das ferramentas no SQLite, renderização e gravação em disco; é a média dos hosts da rodada (cada host gera o seu arquivo).
- **Baseline manual e E3 não executados** neste ciclo (decisão de escopo).
- **VMs clonadas e com Windows Update pausado.** LAB-PC02 e LAB-PC03 são cópias (Export/Import do Hyper-V) da LAB-PC01; as atualizações foram pausadas para não interferir nos tempos — num laboratório real, atualizações concorreriam com a sincronização.
- **Memória limitada.** Host com 16 GB de RAM: VMs com memória dinâmica (2–4 GB) e Docker limitado a 3 GB; com N = 3 o host fica próximo do limite.

## Incidentes durante as execuções

<!-- os scripts anexam linhas abaixo; acrescente observações manuais também -->
- 2026-11-17T18:14:44.018Z [E1] gabarito revisado e confirmado pela autora antes da execução.

## 2026-11-21 — Ensaio E2 descartado (bug no gerador de playbook)

O primeiro ensaio (`--cenarios 1 --reps 1 --sem-restaurar`) não executou nenhuma tarefa: o Ansible rejeitou o playbook antes de começar.
Causas, corrigidas em `vm-connect-api/app/playbook_tools/generator.py`:
- nomes de variável `register` montados com o slug da ferramenta (ex.: `synclab_download_visual-studio-code`); hífen não é permitido em variável do Ansible;
- módulo de atalho referenciado como `ansible.windows.win_shortcut` (o correto é `community.windows.win_shortcut`).
O conjunto de ferramentas (fingerprint `885e5d3539c2a1c7`) não mudou. Arquivos do ensaio descartado guardados em `results/raw/ensaio_falho_20261121/`.

## 2026-11-21 — Segundo ensaio E2: validação não lida + 3 ferramentas com problema

O segundo ensaio executou o playbook (LAB-PC01=completed, 7,3 min), mas todas as ferramentas saíram como `unknown`:
- **Validação final com erro de sintaxe PowerShell** (`GetEnvironmentVariable(PYTHONHOME, Machine)` sem aspas) — o script inteiro não rodava e não imprimia nada. Corrigido no gerador; os 6 scripts PowerShell do playbook passam no parser.
- **VS Code**: URL sem nome de arquivo (`.../download?build=stable&os=win32-x64`) era salva como `download` sem extensão → `CreateProcess` falhava. Corrigido (arquivo recebe a extensão do método). Em seguida, o instalador abria o editor ao terminar e o `wait_for_children` travava a task; corrigido com `/MERGETASKS=!runcode`. Testado isoladamente na LAB-PC01: instala em ~54 s.
- **Python 3.11**: instalado só para o usuário `administrador` (`AppData\Local\Programs`), pois os argumentos genéricos de EXE (`/S /VERYSILENT`) não são os do instalador do Python. Pendente de decisão.
- **PostgreSQL**: pacote Chocolatey `postgresql` → dependência `postgresql18`, instalador EnterpriseDB saiu com código 1. Pendente de decisão.
Arquivos do ensaio guardados em `results/raw/ensaio_2_20261121/`.

### Decisões da autora (2026-11-21), antes da bateria oficial
- **Python 3.11**: trocado para Chocolatey `python311` (instala para todos os usuários em `C:\Python311`; `PYTHONHOME` ajustado). Testado na LAB-PC01: instala com sucesso.
- **PostgreSQL**: mantido (Chocolatey `postgresql`). O instalador EnterpriseDB falha em sessão remota não interativa (SSH/Ansible) — testado com `postgresql18` e `postgresql16`, e com TEMP alternativo; erro `Error writing file ...\temp_check_comspec.bat`, código 1. Entra nos resultados como **falha real**, discutida como limitação de instaladores que exigem sessão interativa.
- Nova impressão digital do playbook registrada em `results/raw/playbook_atual.json`.
