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
