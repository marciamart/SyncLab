# Playbook Padrão (Perfil Padrão do Laboratório)

## Objetivo

Definir o comportamento **atual e permanente** do Playbook `default_profile.yml` utilizado pelo SyncLab durante a sincronização de cada máquina Windows do laboratório.

Durante o MVP existe apenas um Playbook. Ele é **gerado automaticamente pelo Backend em `_write_default_playbook()`** (módulo `app/ansible/runner.py`) **na primeira vez que uma sincronização for disparada** — nunca é editado manualmente.

---

## Localização (Real, Runtime)

Dentro do container Docker, montado em volume nomeado:

```
/srv/data/playbooks/default_profile.yml
```

No código-fonte:

- **Gerador Python:** [runner.py / _write_default_playbook()](file:///c:/Users/Márcia%20Martins/OneDrive/Desktop/UFC/TCC/projeto/vm-connect-api/app/ansible/runner.py#L91-L311)
- **Arquivo YAML efetivamente gerado:** [app/ansible/playbooks/default_profile.yml](file:///c:/Users/Márcia%20Martins/OneDrive/Desktop/UFC/TCC/projeto/vm-connect-api/app/ansible/playbooks/default_profile.yml)

---

## Responsabilidades

O Playbook tem o **escopo mínimo obrigatório definido para o TCC**:

1. Realizar o ping inicial de conectividade (SSH OU WinRM/PSRP, fallback inteligente).
2. **Instalar o Chocolatey (gerenciador de pacotes do Windows)** — **essa é a etapa que permite instalar QUALQUER outro software depois**.
3. **Instalar o Java (JDK) na versão 19** (via Chocolatey preferencialmente, com 8 fallbacks de nome de pacote).
4. **Garantir que Java seja instalado MESMO SEM CHOCOLATEY** (fallback final: ZIP oficial da Microsoft OpenJDK 19 baixado diretamente).
5. Configurar as **variáveis de ambiente de máquina**:
   - `%PATH%` — adiciona `choco/bin` + 7 candidatos de `java/bin`
   - `JAVA_HOME` (chave de registro `HKLM\System\CurrentControlSet\Control\Session Manager\Environment`)
6. **Validar** as instalações por **caminho físico completo (sem depender do PATH do processo PowerShell)**.
7. **Não falhar** em nenhuma etapa de rede. `ignore_errors: true / failed_when: false` em tarefas sujeitas a indisponibilidade temporária de repositórios.

**NÃO FAZ PARTE DO MVP:**
- ❌ Instalar VS Code, VLC, Docker Desktop, Git (foram removidos em 2026-08-06)
- ❌ Atualizar Windows Update / Winget / etc.
- ❌ Qualquer outro pacote não listado acima

---

## Estrutura de Tasks REAL (9 tarefas, ordem fixa)

Todas as tarefas são **independentes e idempotentes**. A geração do YAML no Python usa `"\n".join([ r"...", ... ])` com **raw strings** (prefixo `r`) para evitar que escapes como `\b` sejam interpretados como caractere de controle BACKSPACE (#x0008), problema que quebrou o parser do Ansible em versões anteriores.

```
[1] Ping de conectividade (ansible.windows.win_ping OU raw Write-Output synclab-ping-ok)
        ↓  Detecta automaticamente se a conexão é SSH (default) ou WinRM/PSRP
        ↓  Dual check: NÃO FALHA mesmo que um dos dois módulos não disponha
[2] Criar diretório C:\Temp\SyncLab (temp de downloads)
        ↓
[3] INSTALAR CHOCOLATEY
        ↓  creates: C:\ProgramData\chocolatey\bin\choco.exe
        ↓  Instalação oficial via install.ps1 do community.chocolatey.org
        ↓  Fallback offline: extrai chocolatey.zip de releases do GitHub
        ↓  Atribui permissão FULL para Administradores em C:\ProgramData\chocolatey
[4] Atualizar PATH Máquina → C:\ProgramData\chocolatey\bin (ansible.windows.win_path scope=machine)
        ↓
[5] INSTALAR JAVA 19 VIA CHOCOLATEY (8 pacotes em ordem de preferência)
        ↓  (1) microsoft-openjdk19
        ↓  (2) microsoft-openjdk-19
        ↓  (3) microsoft-jdk19
        ↓  (4) openjdk19
        ↓  (5) temurin19
        ↓  (6) temurin
        ↓  (7) zulu19
        ↓  (8) zulu17 (último recurso JDK LTS)
        ↓  creates: testa em 7 caminhos físicos (Microsoft / Eclipse Adoptium / Zulu / Temurin)
        ↓  choco install <pkg> -y --no-progress --limit-output --timeout 1200 --ignore-checksums
        ↓  ⚠️ FALLBACK FINAL SEM CHOCOLATEY:
              Baixa microsoft-openjdk-19.0.2.zip oficial → Expand-Archive →
              C:\Program Files\Microsoft\jdk-19.0.2-hotspot\ → icacls grant
[6] Atualizar PATH Máquina → 7 candidatos de java/bin (win_path scope=machine)
        ↓  (Microsoft, Eclipse Adoptium, Java Oracle, Zulu, Temurin 19/17)
[7] DEFINIR JAVA_HOME (Registry HKLM\System\...\Environment\JAVA_HOME)
        ↓  Escolhe o PRIMEIRO diretório pai de java.exe que existir fisicamente
        ↓  NÃO FALHA caso nenhum caminho exista ainda → só não define JAVA_HOME
[8] (REMOVIDO EM 2026-08-06 — NÃO EXISTE MAIS)
        ↓  Tarefas VLC, VS Code, PATH Code/bin — removidas por decisão de escopo
[9] VALIDAÇÃO FINAL POR CAMINHO COMPLETO (não depende PATH)
        ↓  Show-Version Chocolatey (--version)
        ↓  Show-Version Java (-version)
        ↓  Exibe valor de [Environment]::GetEnvironmentVariable('JAVA_HOME','Machine')
        ↓  exit 0 sempre (nunca falha por software ausente)
```

---

## Idempotência

Todas as tasks de instalação aplicam **dois níveis de guarda**:

### (a) Guarda RÁPIDA (no começo do script PowerShell)
`Test-Path <binário>`: se o arquivo já existir, escreve `*_jah_instalado` e `exit 0`.
- Ex.: `if (Test-Path 'C:\ProgramData\chocolatey\bin\choco.exe') { Write-Output 'choco_jah_instalado'; exit 0 }`

### (b) Guarda do Ansible
No final de cada `win_shell` que executa instalação:
```yaml
ignore_errors: true
failed_when: false
```
Para evitar que indisponibilidades de rede ou repositórios Chocolatey quebrem o fluxo inteiro.

### Resultado esperado em reexecuções
```
PLAY RECAP ******************************************************************
host-uuid   : ok=9  changed=0  unreachable=0  failed=0
```

---

## Nomes de Tarefas (importantes — usados para diagnóstico quando há falha)

Os nomes abaixo são **parsed pelo SyncService no backend** (`_summary_from_result`) para exibir `tarefa_falhou=TASK[...]` para o usuário na UI quando `exit_code ∈ {1,2}` ou `exit_code=4` com `PLAY RECAP`:

1. `Ping conectividade maquina (duplo fallback)`
2. `Criar diretorio temporario SyncLab`
3. `Instalar Chocolatey via Bootstrap oficial PowerShell`
4. `Atualizar PATH da maquina com Chocolatey bin`
5. `Instalar Java 19 via Chocolatey (multiplos pacotes fallback)`
6. `Atualizar PATH da maquina com Java bin (multiplos candidatos)`
7. `Definir JAVA_HOME na variavel de ambiente Machine`
8. `Validacao final - softwares instalados (caminhos completos, nao depende PATH)`

---

## Boas Práticas (Implementadas)

- ✅ **Apenas módulos da coleção oficial** `ansible.windows.*`
- ✅ **Nenhum `win_package`** (esse módulo falha com `CreateProcessW Win32Error 193` quando a conexão é SSH+powershell, então foi substituído por `ansible.windows.win_shell` + `Start-Process -Wait -PassThru -NoNewWindow`)
- ✅ **Nenhum comentário no YAML** (para facilitar inspeção sem caracteres estranhos)
- ✅ **Strings raw `r"C:\..."`** em TODO o Python que gera YAML (evita BACKSPACE #x0008)
- ✅ **Tudo sai no stdout** para backend interpretar progresso
- ✅ **Fallback robusto**: se Chocolatey falhar, Java é instalado de qualquer forma via ZIP direto

---

## Futuras Evoluções (compatibilidade com arquitetura)

Para adicionar novos pacotes: basta incluir novas tasks entre [7] e [8] do `_write_default_playbook()`, depois incluir no bloco de validação final. A arquitetura já suporta múltiplos perfis (futuramente) sem precisar alterar o runner.

---

## Critérios de Aceite FINAL (válidos para o Playbook)

### CA-PLAY-001
Uma execução da sincronização deve resultar em:
```
ok=9  changed=N  unreachable=0  failed=0
```

### CA-PLAY-002
Após a execução, os dois arquivos abaixo devem **existir fisicamente** na máquina alvo:
- `C:\ProgramData\chocolatey\bin\choco.exe`
- Pelo menos UM dos 7 candidatos de `java.exe` (Microsoft, Adoptium, Temurin, Zulu)

### CA-PLAY-003
Abrir um **NOVO PowerShell** na máquina alvo deve funcionar:
```powershell
java -version        # exibe openjdk version 19.x
choco --version      # exibe 2.x ou superior
echo $env:JAVA_HOME  # aponta para a raiz do JDK
```

### CA-PLAY-004
Idempotência: rodar a sincronização 2x seguidas deve produzir `changed=0` na segunda vez.

### CA-PLAY-005
Se **nenhum repositório Chocolatey responder**, a máquina ainda assim fica com Java 19 instalado (garantido pelo fallback ZIP direto da Microsoft).
