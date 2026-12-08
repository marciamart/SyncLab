# Sincronização da Máquina (Funcionalidade — SPEC FINAL ATUALIZADO)

## Objetivo

Permitir que o administrador sincronize uma máquina previamente cadastrada no SyncLab através da execução de um Playbook do Ansible.

A sincronização é **a etapa FINAL do fluxo end-to-end**: ela **realmente instala e valida** o perfil padrão do laboratório (Chocolatey primeiro, depois Java 19) na máquina alvo.

Durante o MVP existe apenas um perfil de instalação, denominado **Perfil Padrão**, descrito em detalhe em [`playbook.md`](./playbook.md). Qualquer menção a VS Code, VLC, Git ou Docker Desktop no MVP foi **removida do escopo** em 06/08/2026.

---

## Contexto

Após o Bootstrap registrar a máquina (`SyncLab-Setup.ps1`) e o Heartbeat manter o inventário fresco, o administrador pode iniciar uma sincronização diretamente pelo painel.

O Backend sempre regenera o inventário ANTES do playbook e usa **`--limit <MACHINE_UUID>`** (não hostname) para evitar o clássico bug do `exit_code=4` (No hosts matched).

O usuário NUNCA executa comandos Ansible manualmente. Tudo ocorre via UI.

---

## Atores (confirmados)

| Ator | Responsabilidade |
|------|-----------------|
| Administrador | Clica "Sincronizar Máquina" na UI, acompanha progresso, valida resultado. |
| Backend (FastAPI) | Valida autenticação, confere pré-condições, regenera inventário, cria sync_job, dispara thread background. |
| SyncService (app/sync) | Core do fluxo. Interpreta exit_code, extrai `tarefa_falhou=TASK[...]`, atualiza progresso, salva diagnóstico. |
| Inventory Generator | Reescreve `inventory.yml` a partir do SQLite sempre que uma sincronização começa. |
| Ansible (core) | Executa `default_profile.yml` via SSH contra a máquina Windows (shell PowerShell DefaultShell). |
| Máquina Alvo | Windows Desktop, OpenSSH Server, conta BUILTIN Administrador HABILITADA, recebe os comandos, instala Chocolatey → Java 19. |

---

# Requisitos Funcionais (Atualizados / FINAL)

## RF-001 (mantido)
O sistema deverá permitir iniciar uma sincronização através do botão **Sincronizar Máquina**.

## RF-002 (mantido)
Antes da execução, o sistema deverá validar se a máquina está apta para gerenciamento remoto (`ansible_ready = true` e `bootstrap_completed = true` e não há outra running).

## RF-003 (ATUALIZADO)
O sistema deverá executar o **Playbook Padrão (Perfil Padrão)** do laboratório. Conteúdo esperado em 2026: **Chocolatey primeiro, depois Java 19, depois variáveis PATH/JAVA_HOME e validação final**. Nenhum outro pacote no MVP.

## RF-004 (mantido)
Durante a sincronização deverá ser exibido o progresso da execução, com percentual e etapa atual.

## RF-005 (mantido)
Ao término da sincronização o sistema deverá informar se a operação foi concluída com **status completed (100%)** ou **status failed (90% + diagnóstico)**.

## RF-006 (mantido)
O sistema deverá registrar TODAS as execuções realizadas na tabela `sync_jobs` do SQLite, incluindo: sync_uuid, máquina, status, progresso, logs, tempos de início/fim, duração.

## RF-007 (mantido)
Não deverá ser permitido iniciar duas sincronizações em paralelo para a **mesma máquina**. A proteção existe em 2 níveis: memória e banco.

## RF-008 (ATUALIZADO)
Caso a comunicação SSH falhe, a sincronização deverá ser interrompida e o frontend deverá mostrar **diagnóstico amigável**, não apenas o exit_code cru.

## RF-009 (ATUALIZADO)
O sistema deverá **sempre** atualizar o inventário do Ansible antes de cada sincronização (automático). Não existe endpoint manual de refresh.

## RF-010 ✅ **NOVO — UUID como chave do host no inventário**
O inventário do Ansible deverá usar **`machine_uuid` como nome do host**, não hostname. O comando `ansible-playbook` usa `--limit <MACHINE_UUID>` e **pré-valida** a existência do host com `ansible-inventory --host <MACHINE_UUID>` para evitar exit_code=4 falso.

## RF-011 ✅ **NOVO — Diagnóstico Inteligente do exit_code=4**
Quando o Ansible retorna exit_code=4, o SyncService **diferencia dois casos**:
1. Inventário/hosts realmente não encontrados → `diagnostico=exit_code=4_inventario_hosts_nao_encontrados`
2. **Falha de TASK DENTRO do playbook** (mas inventário estava ok — existe `PLAY RECAP` no stdout) → `diagnostico=exit_code=4_tarefa_falhou_play_recap_existe` + `tarefa_falhou=TASK[...]` + `erro_tarefa=...`.

## RF-012 ✅ **NOVO — Garantia de instalação permanente do Chocolatey**
A sincronização deve instalar **o Chocolatey ANTES** de tentar instalar qualquer outro software. Se o repositório oficial do Chocolatey estiver indisponível, utiliza **fallback offline via ZIP GitHub**. O playbook não deve falhar por indisponibilidade de rede temporária.

## RF-013 ✅ **NOVO — Garantia de instalação permanente do Java 19**
Após instalar/confirmar o Chocolatey, deve tentar instalar o Java 19 em **8 nomes de pacotes diferentes** (fallback cascade: `microsoft-openjdk19 → microsoft-jdk19 → openjdk19 → temurin19 → temurin → zulu19 → zulu17`). Se TODOS os pacotes do Chocolatey falharem, utiliza **fallback FINAL** baixando o ZIP oficial da Microsoft OpenJDK 19.0.2 e extraindo em `C:\Program Files\Microsoft\jdk-19.0.2-hotspot`.

## RF-014 ✅ **NOVO — PATH e JAVA_HOME definidos na Máquina (não usuário)**
Após instalar o Java, deve adicionar **7 candidatos** de `java\bin` no `%PATH%` de escopo **Machine** (Registry HKLM, não do usuário) e definir `JAVA_HOME` na mesma chave, apontando para o primeiro diretório raiz válido do JDK.

## RF-015 ✅ **NOVO — Validação final sem depender do PATH do processo**
A última task do playbook valida os binários por **caminho físico completo**: `Test-Path` + `& $fullPath -version` (Chocolatey, Java). Isso evita falsos negativos de CommandNotFoundException quando o PowerShell do Ansible abriu ANTES do PATH ser atualizado.

## RF-016 ✅ **NOVO — Segurança de geração do YAML (sem BACKSPACE / tab)`
O Backend gera o playbook usando a técnica `"\n".join([ r"...", ... ])` com **raw strings** Python, para que nenhum caractere de controle (como `\b` BACKSPACE ASCII #x0008) apareça no YAML final. Foi um bug real em versões anteriores que quebrava o parser do Ansible.

---

# Critérios de Aceite (FINAL, atualizados)

## CA-001 (mantido)
Ao clicar em **Sincronizar Máquina**, o Backend cria um sync_job (status=waiting) e inicia a thread background de execução em menos de 3 segundos.

## CA-002 (mantido)
O progresso é atualizado em múltiplos checkpoints (0 → 10 → 25 → 35 → 50 → 65 → 85 → 90 → 100), nunca fica parado em um % só.

## CA-003 (ATUALIZADO)
Os dois softwares do Perfil Padrão são **realmente instalados** na máquina após uma sincronização com status=completed:
- `C:\ProgramData\chocolatey\bin\choco.exe` (ou equivalente)
- Pelo menos um `java.exe` válido, mostrando versão 19.x quando executado via caminho completo.

## CA-004 (mantido)
Ao término da sincronização é exibido o resultado final e o botão é reabilitado.

## CA-005 (ATUALIZADO)
Caso ocorra falha de comunicação ou de TASK, o sistema exibe o **nome da task que falhou** (`tarefa_falhou=TASK[...]`) e um diagnóstico amigável, não só um código.

## CA-006 (mantido)
Duas sincronizações simultâneas da mesma máquina são bloqueadas pelo Backend em 2 níveis (memória + banco), nunca chegam a rodar.

---

# Fora do Escopo (Atualizado em 06/08/2026)

Esta funcionalidade NÃO contempla:

- ❌ Escolha de softwares pela interface (tudo ou nada no Perfil Padrão)
- ❌ Criação automática de playbooks
- ❌ Instalação seletiva de múltiplas máquinas simultâneas (só `--limit 1`)
- ❌ Perfis personalizados / múltiplos perfis (a arquitetura suporta, mas não UI)
- ❌ Agendamento / recorrência de sincronizações
- ❌ Rollback de instalações
- ❌ VS Code, VLC, Git, Docker Desktop, Node.js, etc. — foram removidos para o MVP focar no end-to-end.
- ❌ Winget / Scoop como gerenciadores de pacote (só Chocolatey + fallback ZIP direto)

---

# Regras de Negócio (ATUALIZADO)

A sincronização somente poderá ser iniciada caso:

1. O usuário esteja autenticado (Bearer token válido)
2. A máquina esteja registrada
3. O Bootstrap tenha sido concluído (`bootstrap_completed = true`)
4. O último Heartbeat não seja mais antigo que o limite configurado
5. `ansible_ready = true`
6. Não exista outra sincronização em andamento para a mesma máquina (nível DB + memória)

Caso qualquer uma dessas condições não seja atendida, o processo é interrompido antes da execução do Playbook, retornando **HTTP 409 Conflict** ou 412 Precondition Failed (conforme código), com a descrição do motivo.

---

# Notas Técnicas (100% fiel ao código)

- O Backend utiliza FastAPI 0.110+ com lifespan startup.
- O gerenciamento é realizado pelo Ansible-core (>= 2.16), coleção `ansible.windows`.
- A comunicação ocorre via **SSH (OpenSSH Server for Windows)**, usuário `administrador`, chave Ed25519, shell PowerShell 5.1 (DefaultShell via Registry).
- O inventário é **regenerado do SQLite** no startup do backend e ANTES de cada sincronização individual.
- O playbook é gerado automaticamente na primeira sincronização, via `_write_default_playbook()` em `app/ansible/runner.py`.
- A execução ocorre via subprocess com `Popen`, stdout/stderr capturados em tempo real.
- O diagnóstico de falhas é centralizado no `_summary_from_result()` do `sync/service.py`.
