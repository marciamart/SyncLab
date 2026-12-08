# Protocolo de testes do SyncLab

## Objetivo
Medir, em máquinas reais do laboratório, quanto tempo o SyncLab leva para provisionar o perfil de ferramentas, quantas ferramentas ele consegue instalar e como a rede influencia isso. O objetivo é poder comparar cenários: número de máquinas, máquina limpa × já provisionada, redes diferentes.

## Onde ficam os resultados
Todas as máquinas são sincronizadas pelo mesmo servidor, então os resultados ficam todos no banco desse servidor. Não importa em quantas máquinas o teste rodou.

- **Página Testes do painel**: botões `execucoes.csv` e `ferramentas.csv`, por rodada ou "Exportar tudo".
- **Pasta `resultados/` do projeto**, no PC servidor, quando o deploy é feito pelo `deploy-lab.ps1`: cada execução de uma rodada é anexada automaticamente a `resultados/execucoes.csv` e `resultados/ferramentas.csv` assim que termina.

Os CSVs usam `;` como separador, vírgula como decimal e UTF-8 com BOM, então abrem direto no Excel em português. Os horários estão em UTC-3; para outro fuso, ajuste `SYNCLAB_TZ_OFFSET_HOURS` no `.env`.

## Métricas

### execucoes.csv: uma linha por máquina por rodada
| Coluna | O que é | Como é medido |
|---|---|---|
| `rodada`, `rodada_id` | Rodada de teste | Nome dado na página Testes |
| `hostname`, `ip`, `mac`, `sistema`, `versao_so` | Dados da máquina **no momento do teste** | Retrato do cadastro no início da execução |
| `status` | `completed`: todas as ferramentas confirmadas. `completed_with_errors`: alguma ferramenta falhou. `failed`: a sincronização não terminou. `skipped`: a máquina não estava pronta (offline / sem bootstrap) | — |
| `inicio`, `fim`, `duracao_s` | Tempo total da sincronização (s) | Do início do job até o fim, incluindo o preparo (inventário, playbook) e o Ansible |
| `tempo_ansible_s` | Só a parte do Ansible (s) | Do início da 1ª task até o fim do `ansible-playbook` |
| `ferramentas_total` | Ferramentas habilitadas no playbook | — |
| `instaladas` / `ja_instaladas` / `falhas` / `desconhecidas` | Resultado por ferramenta | Task de validação final do playbook (`Test-Path` real na máquina), não o exit code do Ansible |
| `taxa_sucesso_pct` | (instaladas + já instaladas) / total × 100 | — |
| `latencia_tcp_media_ms`, `_min_ms`, `_max_ms` | Latência de rede servidor → máquina | 3 conexões TCP na porta 22 (SSH) antes do Ansible, sem autenticar |
| `ping_ansible_s` | Tempo para "alcançar" a máquina via Ansible (s) | Duração das tasks `01.` (ping/SSH), incluindo o handshake SSH |
| `erro` | Motivo da falha / do pulo | — |

### ferramentas.csv: uma linha por ferramenta por execução
| Coluna | O que é |
|---|---|
| `ferramenta`, `nome_exibicao`, `metodo` | Identificação e método de instalação (`chocolatey`, `zip`, `msi`, `exe`) |
| `status` | `installed`, `already_installed`, `failed` ou `unknown` |
| `duracao_s` | Do início da task de instalação dessa ferramenta até o início da próxima ferramenta (ou da validação final). Inclui variáveis de ambiente e atalho dela |
| `mensagem` | Motivo da falha, quando houver |

## Procedimento

1. **Preparação**
   - Subir o servidor no laboratório (`.\deploy-lab.ps1`).
   - Fazer o bootstrap de cada máquina pelo `SyncLab-Setup.ps1`. Todas devem aparecer como "pronta" na página Testes.
   - Definir o playbook (ferramentas) em Configurações e **não alterá-lo** durante uma série de rodadas. Registrar nas observações qual playbook foi usado.
2. **Cenário A, máquina limpa (instalação):** máquinas recém-formatadas ou com as ferramentas desinstaladas. Criar a rodada (ex.: `A1 - 5 maquinas limpas`) com as máquinas selecionadas e iniciar.
3. **Cenário B, já provisionada (idempotência):** sem mexer nas máquinas, rodar de novo (ex.: `B1 - 5 maquinas reexecucao`). O esperado é `ja_instaladas` = total e um tempo bem menor.
4. **Escalabilidade (opcional):** repetir o cenário A com 1, 2, 4, 8… máquinas para ver como o tempo total da rodada cresce com o paralelismo.
5. **Repetições:** pelo menos 3 rodadas por cenário, para calcular média e desvio padrão.
6. **Coleta:** "Exportar tudo" na página Testes, ou copiar a pasta `resultados/`.

Durante as rodadas, registre nas observações tudo que possa influenciar os números: horário, outras atividades na rede, a máquina servidora usada.

## Sugestões de análise
- Tempo médio e desvio padrão por máquina (`duracao_s`) em cada cenário.
- Tempo médio por ferramenta (`ferramentas.csv`, agrupado por `ferramenta`): mostra quais ferramentas dominam o tempo.
- Taxa de sucesso por rodada e por ferramenta.
- Tempo total da rodada (máximo de `fim` − mínimo de `inicio`) × número de máquinas: escalabilidade da execução paralela.
- Correlação entre `latencia_tcp_media_ms` / `ping_ansible_s` e `duracao_s`.

## Limitações conhecidas
- O tempo por ferramenta é medido pelo início de cada task do Ansible. Por isso a primeira ferramenta inclui eventuais downloads, e a última vai até a validação final.
- A latência TCP mede a rede até a porta do SSH. Se o firewall da máquina recusar a conexão, ela aparece como "sem resposta" mesmo com a máquina ligada.
- Sincronizações disparadas pelo Painel (fora de uma rodada) não entram nos CSVs.
