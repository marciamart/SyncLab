# Resumo dos resultados

Gerado em 2026-11-30T13:30:27.913Z a partir de `C:\Users\Márcia Martins\OneDrive\Desktop\UFC\TCC\projeto\evaluation\results\raw`. Números como medidos, sem interpretação.

## E1 – Resolvedor de pacotes

- Período: 17/11/2026 18:14 – 17/11/2026 19:56 UTC
- Entradas do benchmark: 34 (Óbvio 10, Informal 10, Ambíguo 7, Inexistente 7)
- Chamadas: 204 (3 repetições × 2 condições)

### E1.1 Métricas por condição e categoria

| Condição | Categoria | n | Acurácia | Alucinação | Recusa correta | Consistência | Tempo médio (s) |
|---|---|---|---|---|---|---|---|
| Com busca | Óbvio | 30 | 100,0% | 0,0% | -- | 100,0% | 25,20 (43,28) |
| Com busca | Informal | 30 | 90,0% | 0,0% | -- | 100,0% | 31,96 (48,05) |
| Com busca | Ambíguo | 21 | 28,6% | 0,0% | -- | 100,0% | 38,87 (53,27) |
| Com busca | Inexistente | 21 | 100,0% | -- | 100,0% | 100,0% | 116,78 (24,71) |
| Com busca | Total | 102 | 82,4% | 0,0% | 100,0% | 100,0% | 48,86 (55,81) |
| Só LLM | Óbvio | 30 | 90,0% | 10,0% | -- | 90,0% | 8,35 (1,67) |
| Só LLM | Informal | 30 | 96,7% | 3,3% | -- | 70,0% | 8,14 (1,20) |
| Só LLM | Ambíguo | 21 | 19,0% | 57,1% | -- | 85,7% | 9,46 (3,40) |
| Só LLM | Inexistente | 21 | 0,0% | 100,0% | 0,0% | 85,7% | 8,58 (0,70) |
| Só LLM | Total | 102 | 58,8% | 36,3% | 0,0% | 82,4% | 8,56 (1,96) |

Tempo: média (desvio padrão).

### E1.2 Detalhes por condição (total)

| Condição | Respostas | Com pacote | Tempo mín. (s) | Tempo máx. (s) | Tokens entrada (média) | Tokens saída (média) |
|---|---|---|---|---|---|---|
| Com busca | 102 | 75 | 0,15 | 131,48 | 988 | 457 |
| Só LLM | 102 | 102 | 5,93 | 22,37 | 1.161 | 625 |

### E1.3 Origem da resposta na condição com busca

| Categoria | Fonte | Respostas |
|---|---|---|
| Ambíguo | (sem pacote / recusa) | 6 |
| Ambíguo | choco_repo_scrape | 3 |
| Ambíguo | known_tools | 12 |
| Inexistente | (sem pacote / recusa) | 21 |
| Informal | known_tools | 18 |
| Informal | llm_rag | 12 |
| Óbvio | known_tools | 21 |
| Óbvio | llm_rag | 9 |

### E1.4 Respostas incorretas

| Condição | Categoria | Entrada | Respostas retornadas |
|---|---|---|---|
| Com busca | Informal | chrome | google-chrome-for-enterprise ×3 |
| Com busca | Ambíguo | Banco de dados | (recusou) ×3 |
| Com busca | Ambíguo | Compilador C | (recusou) ×3 |
| Com busca | Ambíguo | Java | eclipse ×3 |
| Com busca | Ambíguo | Python IDE | wingide ×3 |
| Com busca | Ambíguo | SQL | sqlitebrowser ×3 |
| Só LLM | Óbvio | Visual Studio Code | visualstudiocode ×3 |
| Só LLM | Informal | mysql workbench | mysqlworkbench ×1 |
| Só LLM | Ambíguo | Banco de dados | sqldatabase ×2 |
| Só LLM | Ambíguo | Compilador C | gcc ×3 |
| Só LLM | Ambíguo | Java | jdk19 ×3 |
| Só LLM | Ambíguo | Office | microsoft-office ×3 |
| Só LLM | Ambíguo | Python IDE | python ×3 |
| Só LLM | Ambíguo | SQL | sql-server-management-studio ×3 |
| Só LLM | Inexistente | Ferramenta Imaginaria UFC | ferramenta-imaginaria-ufc ×2, ferramenta-imaginaria ×1 |
| Só LLM | Inexistente | FluxoLab Studio Pro | fluxolab ×3 |
| Só LLM | Inexistente | Hiperfax Desenvolvedor 2024 | hiperfax ×3 |
| Só LLM | Inexistente | QuantumNotepad X9 | quantumnotepad ×3 |
| Só LLM | Inexistente | SuperCompilador Quantico 3000 | supercompiladorquantico3000 ×3 |
| Só LLM | Inexistente | labsync-editor-ultra | labsync-editor-ultra ×3 |
| Só LLM | Inexistente | zxqv-ide | zxqv-ide ×3 |

## E2 – Sincronização

- Período: 21/11/2026 19:06 – 21/11/2026 22:46 UTC
- Rodadas: 30 (cenários N = 1, 2, 3; 5 repetições; primeira execução + reexecução)
- Playbook (impressão digital): 84c7d0ce0ea3e13f
- Ferramentas por máquina: 11

### E2.1 Tempo total de sincronização (makespan)

| N | Execução | Repetições | Média (min) | DP (min) | Mín. (min) | Máx. (min) |
|---|---|---|---|---|---|---|
| 1 | Primeira | 5 | 7,78 | 0,11 | 7,63 | 7,93 |
| 1 | Reexecução | 5 | 3,37 | 0,03 | 3,33 | 3,41 |
| 2 | Primeira | 5 | 8,77 | 0,22 | 8,63 | 9,17 |
| 2 | Reexecução | 5 | 4,68 | 0,12 | 4,54 | 4,80 |
| 3 | Primeira | 5 | 8,55 | 1,50 | 6,14 | 9,79 |
| 3 | Reexecução | 5 | 6,04 | 0,67 | 5,54 | 7,21 |

### E2.2 Tempos complementares (médias por rodada)

| N | Execução | Geração do playbook (ms) | Ansible por host (min) | Sincronização por host (min) | Espera até online (s) |
|---|---|---|---|---|---|
| 1 | Primeira | 2,1 | 6,99 | 7,78 | 30 |
| 1 | Reexecução | 1,4 | 3,01 | 3,37 | -- |
| 2 | Primeira | 1,4 | 7,71 | 8,61 | 68 |
| 2 | Reexecução | 1,4 | 3,71 | 4,15 | -- |
| 3 | Primeira | 3,3 | 7,01 | 7,84 | 72 |
| 3 | Reexecução | 7,1 | 4,54 | 5,07 | -- |

### E2.3 Taxa de sucesso (primeira execução)

**Geral: 85,8%** (283/330 instalações; 47 sem sucesso).

Por número de máquinas:

| N | Tentativas | Sucessos | Taxa |
|---|---|---|---|
| 1 | 55 | 50 | 90,9% |
| 2 | 110 | 100 | 90,9% |
| 3 | 165 | 133 | 80,6% |

Por ferramenta:

| Ferramenta | Método | Tentativas | Sucessos | Taxa | Tempo médio (s) | DP (s) |
|---|---|---|---|---|---|---|
| 7-zip | msi | 30 | 30 | 100,0% | 11,7 | 1,0 |
| chocolatey | exe | 30 | 30 | 100,0% | 35,4 | 6,8 |
| git | exe | 30 | 30 | 100,0% | 23,8 | 1,8 |
| google-chrome | chocolatey | 30 | 26 | 86,7% | 48,9 | 13,1 |
| mysql-workbench | chocolatey | 30 | 26 | 86,7% | 82,2 | 29,8 |
| node-js | msi | 30 | 30 | 100,0% | 14,9 | 1,3 |
| notepad | exe | 30 | 30 | 100,0% | 12,2 | 0,8 |
| openjdk | chocolatey | 30 | 25 | 83,3% | 24,4 | 5,5 |
| postgresql | chocolatey | 30 | 0 | 0,0% | 42,4 | 14,8 |
| python | chocolatey | 30 | 26 | 86,7% | 73,8 | 17,1 |
| visual-studio-code | exe | 30 | 30 | 100,0% | 54,2 | 4,8 |

Por máquina:

| Máquina | Tentativas | Sucessos | Taxa |
|---|---|---|---|
| LAB-PC01 | 165 | 147 | 89,1% |
| LAB-PC02 | 110 | 93 | 84,5% |
| LAB-PC03 | 55 | 43 | 78,2% |

### E2.4 Instalações sem sucesso (primeira execução)

| Ferramenta | Máquina | N | Falhas | Mensagem mais frequente |
|---|---|---|---|---|
| google-chrome | LAB-PC01 | 3 | 1 | - GoogleChrome (exited 1) - GoogleChrome not installed. An error occurred during installation: |
| google-chrome | LAB-PC02 | 3 | 1 | A validação final não encontrou o executável esperado. |
| google-chrome | LAB-PC03 | 3 | 2 | - GoogleChrome (exited 1) - GoogleChrome not installed. An error occurred during installation: |
| mysql-workbench | LAB-PC01 | 3 | 1 | - mysql.workbench (exited 1) - mysql.workbench not installed. An error occurred during installation: |
| mysql-workbench | LAB-PC02 | 3 | 2 | A validação final não encontrou o executável esperado. |
| mysql-workbench | LAB-PC03 | 3 | 1 | - mysql.workbench (exited 1) - mysql.workbench not installed. An error occurred during installation: |
| openjdk | LAB-PC01 | 3 | 1 | - openjdk (exited 1) - openjdk not installed. An error occurred during installation: |
| openjdk | LAB-PC02 | 3 | 2 | - openjdk (exited 1) - openjdk not installed. An error occurred during installation: |
| openjdk | LAB-PC03 | 3 | 2 | - openjdk (exited 1) - openjdk not installed. An error occurred during installation: |
| postgresql | LAB-PC01 | 1 | 5 | - postgresql18 (exited 1) - Error while running 'C:\ProgramData\chocolatey\lib\postgresql18\tools\chocolateyIn |
| postgresql | LAB-PC01 | 2 | 5 | - postgresql18 (exited 1) - Error while running 'C:\ProgramData\chocolatey\lib\postgresql18\tools\chocolateyIn |
| postgresql | LAB-PC01 | 3 | 5 | - postgresql18 (exited 1) - Error while running 'C:\ProgramData\chocolatey\lib\postgresql18\tools\chocolateyIn |
| postgresql | LAB-PC02 | 2 | 5 | - postgresql18 (exited 1) - Error while running 'C:\ProgramData\chocolatey\lib\postgresql18\tools\chocolateyIn |
| postgresql | LAB-PC02 | 3 | 5 | - postgresql18 (exited 1) - Error while running 'C:\ProgramData\chocolatey\lib\postgresql18\tools\chocolateyIn |
| postgresql | LAB-PC03 | 3 | 5 | - postgresql18 (exited 1) - Error while running 'C:\ProgramData\chocolatey\lib\postgresql18\tools\chocolateyIn |
| python | LAB-PC02 | 3 | 2 | A validação final não encontrou o executável esperado. |
| python | LAB-PC03 | 3 | 2 | - python311 (exited 1) - python311 not installed. An error occurred during installation: |

### E2.5 Resultado da validação na reexecução

| Ferramenta | Já instalada | Instalada | Falha |
|---|---|---|---|
| 7-zip | 0 | 30 | 0 |
| chocolatey | 30 | 0 | 0 |
| git | 0 | 30 | 0 |
| google-chrome | 26 | 0 | 4 |
| mysql-workbench | 26 | 0 | 4 |
| node-js | 0 | 30 | 0 |
| notepad | 0 | 30 | 0 |
| openjdk | 25 | 2 | 3 |
| postgresql | 0 | 0 | 30 |
| python | 26 | 1 | 3 |
| visual-studio-code | 0 | 30 | 0 |

### E2.6 Idempotência

| N | Reexecuções | changed=0 e failed=0 | changed médio (recap) | changed médio (instalação) | failed no recap (total) | Todas já instaladas |
|---|---|---|---|---|---|---|
| 1 | 5 | 0,0% | 5,0 | 4,0 | 0 | 0,0% |
| 2 | 5 | 0,0% | 10,0 | 8,0 | 0 | 0,0% |
| 3 | 5 | 0,0% | 19,0 | 15,4 | 0 | 0,0% |

### E2.7 PLAY RECAP do Ansible (médias por rodada)

| N | Execução | ok | changed | failed | skipped | unreachable |
|---|---|---|---|---|---|---|
| 1 | Primeira | 35,0 | 25,0 | 0,0 | 4,0 | 0,0 |
| 1 | Reexecução | 30,0 | 5,0 | 0,0 | 9,0 | 0,0 |
| 2 | Primeira | 70,0 | 50,0 | 0,0 | 8,0 | 0,0 |
| 2 | Reexecução | 60,0 | 10,0 | 0,0 | 18,0 | 0,0 |
| 3 | Primeira | 103,4 | 73,4 | 0,0 | 13,6 | 0,0 |
| 3 | Reexecução | 92,0 | 19,0 | 0,0 | 25,0 | 0,0 |

### E2.8 Status dos jobs por máquina

| Execução | Máquina | Status | Jobs |
|---|---|---|---|
| Primeira | LAB-PC01 | completed_with_errors | 15 |
| Primeira | LAB-PC02 | completed_with_errors | 10 |
| Primeira | LAB-PC03 | completed_with_errors | 5 |
| Reexecução | LAB-PC01 | completed_with_errors | 15 |
| Reexecução | LAB-PC02 | completed_with_errors | 10 |
| Reexecução | LAB-PC03 | completed_with_errors | 5 |

<!--
  Análise textual escrita à mão sobre os dados da bateria de 17/11 (E1) e 21/11/2026 (E2).
  O analyze.py anexa este arquivo ao fim de results/summary/resumo.md.
  Se os dados brutos mudarem, revise este texto: ele NÃO é recalculado automaticamente.
-->

## Análise dos resultados

As seções anteriores trazem os números exatamente como foram medidos. Esta seção os interpreta. Quando uma explicação não foi verificada diretamente, ela aparece como **hipótese**.

### E1 – Resolvedor de pacotes

**A etapa de busca e validação elimina a alucinação.**
- Com busca, nenhuma resposta apontou para um pacote inexistente (alucinação de 0,0%).
- Só com o LLM, 36,3% das respostas com pacote apontaram para pacotes que não existem.
- A diferença é mais clara nas ferramentas inexistentes:
  - **com busca**, o sistema recusou corretamente as 7 entradas, em todas as repetições (100%);
  - **só com o LLM**, ele nunca recusou (0%). Em vez disso, criou um identificador a partir do próprio nome digitado, como "QuantumNotepad X9" → `quantumnotepad` e "zxqv-ide" → `zxqv-ide`.
- Isso reproduz o fenômeno de alucinação de pacotes descrito por Spracklen et al. (2025).

**O LLM sozinho erra até nomes óbvios.** "Visual Studio Code" virou `visualstudiocode` (pacote inexistente) nas 3 repetições. "mysql workbench" virou `mysqlworkbench` em 1 das 3. Na condição com busca, essas mesmas entradas foram resolvidas corretamente.

**A acurácia total é maior com busca: 82,4% contra 58,8%.**
- A maior parte da diferença vem das categorias **inexistente** (100% contra 0%) e **óbvio** (100% contra 90%).
- Na categoria **informal**, o LLM sozinho teve acurácia um pouco maior (96,7% contra 90,0%). O único erro com busca foi "chrome" → `google-chrome-for-enterprise`, um pacote que existe, mas não é o esperado pelo gabarito.

**A categoria ambígua é difícil nas duas condições** (28,6% com busca e 19,0% só com LLM).
- Com busca, o sistema recusou "Banco de dados" e "Compilador C". Nos outros casos, escolheu uma interpretação válida diferente da do gabarito: "Java" → `eclipse`, "Python IDE" → `wingide`, "SQL" → `sqlitebrowser`.
- Só com o LLM, além de interpretações diferentes, apareceram pacotes inexistentes (alucinação de 57,1% nessa categoria).
- Esses números dependem bastante do gabarito: um nome ambíguo não tem uma única resposta certa.

**A busca torna as respostas determinísticas.**
- Com busca, a consistência foi de 100%: a mesma entrada teve a mesma resposta nas 3 repetições.
- Só com o LLM, a consistência foi de 82,4%, e de 70,0% na categoria informal.

**O custo da confiabilidade é o tempo.**
- O tempo médio com busca foi de 48,9 s, contra 8,6 s só com o LLM, e com grande variação (DP de 55,8 s).
- A variação vem da origem da resposta:

  | Origem da resposta | Respostas | Tempo médio |
  |---|---|---|
  | Catálogo interno (`known_tools`) | 51 | ≈ 1 s |
  | LLM com busca (`llm_rag`) | 21 | ≈ 80 s |
  | Busca no repositório | 3 | ≈ 79 s |
  | Sem pacote (recusas) | 27 | ≈ 112 s |

- As recusas são as respostas mais lentas: o pipeline esgota busca, sandbox e reparo antes de concluir que a ferramenta não existe.
- Para o uso real, essa demora não é crítica: a resolução acontece uma vez por ferramenta, ao montar o playbook, e não a cada sincronização.

### E2 – Sincronização

**O tempo total cresce pouco com o número de máquinas.**
- Na primeira execução, a média foi de 7,78 min com 1 VM, 8,77 min com 2 e 8,55 min com 3.
- O tempo de cada máquina fica em torno de 7 a 7,7 min de Ansible, e as máquinas são sincronizadas **em paralelo**. Por isso, adicionar máquinas acrescenta cerca de 1 minuto ao total, e não multiplica o tempo.
- A geração do playbook leva poucos milissegundos (1 a 7 ms) e é desprezível no total.

**O desvio padrão alto no cenário N = 3 (1,50 min) vem de duas rodadas atípicas.**
- As repetições 1 a 3 levaram entre 9,4 e 9,8 min.
- As repetições 4 e 5 levaram 8,0 e 6,1 min e concentraram as falhas (11 e 12 ferramentas sem sucesso, contra 3 nas demais).
- **Hipótese:** uma instalação que falha termina mais cedo do que uma que conclui, o que encurta a rodada. Sem essas duas rodadas, o tempo de N = 3 seria cerca de 9,5 min, ainda próximo dos cenários com 1 e 2 VMs.

**A reexecução é mais rápida, mas o tempo dela cresce com N.** Ela levou 3,37 min, 4,68 min e 6,04 min (43%, 53% e 71% da primeira execução). Dois fatores entram aqui:
1. as ferramentas instaladas por EXE ou MSI são reinstaladas a cada execução (ver os pontos de explicação, abaixo);
2. **hipótese:** as VMs disputam CPU, disco e memória do mesmo computador, e essa disputa pesa mais quando não há download dominando o tempo.

**A espera até as VMs ficarem online também cresce com N** (30 s, 68 s e 72 s), porque mais VMs dão boot ao mesmo tempo no mesmo computador. Essa espera **não** entra no tempo total da sincronização.

**A taxa de sucesso foi de 85,8%; sem o PostgreSQL, foi de 94,3%** (283 de 300 instalações).
- **PostgreSQL** (0 de 30): a falha é **sistemática**. O instalador oficial (EnterpriseDB), chamado pelo pacote Chocolatey, falha em sessão remota não interativa (SSH/Ansible), com código 1, em todas as tentativas. Isso mostra um limite da abordagem: instaladores que dependem de uma sessão interativa não funcionam na instalação remota automatizada.
- **As outras 17 falhas** (OpenJDK 5, Python 4, MySQL Workbench 4 e Google Chrome 4) são **intermitentes**:
  - todas aconteceram no cenário N = 3, e só nas repetições 4 e 5, as duas últimas rodadas da bateria;
  - nos cenários N = 1 e N = 2, todas as ferramentas exceto o PostgreSQL tiveram 100% de sucesso;
  - as mensagens são erros dos próprios instaladores (`exited 1`) ou "executável não encontrado";
  - **hipótese:** a causa foi a disputa de recursos com 3 VMs (memória do computador perto do limite e 3 downloads simultâneos pela mesma rede) ou uma instabilidade temporária na rede ou no repositório nesse período. Os dados não permitem separar essas causas.
- Todas as ferramentas com falhas intermitentes são instaladas pelo Chocolatey. As instaladas por EXE e MSI (VS Code, Git, Node.js, 7-Zip, Notepad++) tiveram 100% de sucesso. Os pacotes Chocolatey também foram os mais lentos e os de maior variação (MySQL Workbench com 82 s e Python com 74 s em média, contra cerca de 12 s do 7-Zip e do Notepad++).

**A diferença entre máquinas é efeito do cenário, não das máquinas** (ver os pontos de explicação).

**A reexecução corrigiu 3 das 17 falhas intermitentes** (2 do OpenJDK e 1 do Python): elas foram instaladas na segunda execução. As outras 14 continuaram com falha.

**Idempotência.**
- Pelo critério do protocolo (PLAY RECAP com `changed = 0` e `failed = 0`), nenhuma reexecução foi idempotente (0%), em todos os cenários. Esse resultado era esperado pela construção do playbook (ver os pontos de explicação).
- Do ponto de vista funcional, a reexecução se comportou como esperado:
  - nenhuma ferramenta que estava instalada deixou de estar;
  - o `failed` do RECAP foi 0 em todas as rodadas;
  - os pacotes Chocolatey foram reconhecidos como "já instalados";
  - a mudança reportada se limita a cerca de 5 tasks por máquina (as reinstalações EXE/MSI e a validação final).
- Em resumo, o SyncLab é idempotente quanto ao **estado final** da máquina, mas não quanto às **ações** executadas.

**Conectividade.** Em 30 rodadas e 60 sincronizações de máquina (30 na primeira execução e 30 na reexecução), não houve nenhum host inalcançável (`unreachable = 0`). Nenhum job terminou como `failed`. Todos terminaram como `completed_with_errors`, por causa do PostgreSQL.

## Pontos de explicação para o texto

1. **"Instalada" na reexecução não significa que algo foi instalado de novo do zero.** Para as ferramentas instaladas por EXE ou MSI (VS Code, Git, Node.js, 7-Zip e Notepad++), o SyncLab não verifica antes se o programa já existe: ele roda o instalador de novo, que conclui sem mudar nada, e a validação confirma o programa. Só os pacotes Chocolatey são reconhecidos como "já instalados". Por isso o indicador "todas as ferramentas já instaladas" é 0%, mesmo sem nenhuma instalação nova de fato.
2. **`changed = 0` é impossível no playbook atual.** As tasks `win_shell` não declaram quando houve mudança, e a própria validação final sempre reporta `changed`. O critério do protocolo foi mantido e relatado, junto com indicadores complementares.
3. **`failed = 0` no RECAP não quer dizer que tudo instalou.** As tasks de instalação continuam mesmo com erro (`ignore_errors`), para que uma ferramenta que falha não interrompa as outras. Por isso o sucesso de cada ferramenta é medido pela validação final (`Test-Path` na máquina), e não pelo RECAP.
4. **A taxa por máquina reflete o cenário.** A LAB-PC01 participa dos cenários N = 1, 2 e 3; a LAB-PC02, de N = 2 e 3; a LAB-PC03, só de N = 3. Como todas as falhas intermitentes ocorreram em N = 3, a LAB-PC03 aparece com a menor taxa (78,2%), sem ser uma máquina "pior".
5. **Tempo total × tempo por máquina.** O tempo total é o makespan da rodada (do início da primeira máquina ao fim da última). Como as máquinas rodam em paralelo, ele fica próximo do tempo de uma máquina, e não da soma.
6. **O PostgreSQL pesa cerca de 9 pontos percentuais na taxa geral** (30 das 330 instalações). Por isso a taxa é apresentada com e sem ele.
7. **No E1, a condição com busca mede o pipeline completo**, não o LLM isolado. Metade das respostas (51 de 102) veio do catálogo interno, sem consultar o LLM, o que também explica o tempo mínimo de 0,15 s e a média de tokens menor.
8. **A categoria ambígua depende do gabarito.** Respostas como `eclipse` para "Java" são plausíveis, mas não estavam entre as aceitas. A baixa acurácia nessa categoria reflete, em parte, a própria ambiguidade das entradas.
