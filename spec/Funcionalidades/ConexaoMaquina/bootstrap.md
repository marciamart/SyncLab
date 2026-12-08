# Bootstrap da Máquina (SYNC-LAB SETUP — REALIDADE FINAL)

## Objetivo

O `SyncLab-Setup.ps1` (localizado em `vm-connect-api/bootstrap-scripts/SyncLab-Setup.ps1`) é o script PowerShell executado pelo técnico em **cada máquina Windows do laboratório**. Ele prepara o computador do zero, de forma **idempotente e completamente automática**, para ingressar no SyncLab.

Ao final do Bootstrap:
1. OpenSSH Server roda automaticamente.
2. Conta `Administrador` local está HABILITADA (Windows Desktop padrão vem desabilitada)
3. SSHD usa PowerShell como DefaultShell (CMD antigo removido)
4. Chave pública Ed25519 do servidor autoriza login via Administradores
5. Scheduled Task Heartbeat criada para inventário sempre fresco
6. Machine UUID salvo em `C:\ProgramData\SyncLab\machine.json` com permissão SYSTEM-only (protegido contra alteração)

---

## Responsabilidades (Bootstrap Real)

O Setup realiza estas responsabilidades (ordem de execução):

| Etapa | Sub-rotina no script | O que faz |
|-------|---------------------|-----------|
| 0 | `Requires -RunAsAdministrator` | Auto-eleva se não for admin. |
| 1 | `Test-BootstrapAlreadyCompleted` | Verifica `C:\ProgramData\SyncLab\machine.json` com UUID válido → se sim, **executa só o Heartbeat uma vez e sai**. |
| 2 | `Install-OpenSSHServer` | Instala `Microsoft-OpenSSH.Server~~~~0.0.1.0` via Capability. |
| 3 | `Set-SshdAutomatic` | Set-Service sshd startup=Automatic + Start-Service. |
| 4 | ✅ **`Enable-BuiltinAdministratorAccount -FallbackPassword 'SenhaForte...'`** | HABILITA a conta NT AUTHORITY\BUILTIN\Administrador + define senha forte permanente. |
| 5 | ✅ **`Set-SshdDefaultShell`** | Escreve Registry `HKLM:\SOFTWARE\OpenSSH`: DefaultShell + DefaultShellArgs. Restarta sshd. |
| 6 | `New-FirewallRuleSsh` | Netsh/Native Firewall libera TCP 22 inbound profiles=Domain,Private,Public. |
| 7 | `Get-ServerPublicKey` | `GET $env:SyncLabServer/bootstrap/public-key` → retorna `ssh-ed25519 AAAA...`. |
| 8 | `Install-AuthorizedKeyForAdministrators` | Cria `C:\ProgramData\ssh\administrators_authorized_keys` + ACL `NT AUTHORITY\SYSTEM:FULL / BUILTIN\Administrators:FULL` (requisito obrigatório de segurança do OpenSSH Windows). |
| 9 | `Invoke-MachineRegistration` | Coleta hostname/IP/MAC/OS/Version → POST `/machines/register` (upsert). Salva `C:\ProgramData\SyncLab\machine.json` com retorno. |
| 10 | `Install-SyncLabAgent` | Grava `SyncLab-Agent.ps1` (recebido em base64 no download) em `C:\ProgramData\SyncLab\`, validando a sintaxe antes. |
| 11 | `Install-SyncLabTasksViaAgent` | Chama `SyncLab-Agent.ps1 -Mode Install`: registra `SyncLab.Heartbeat` e `SyncLab.Watchdog` via XML e envia o primeiro heartbeat. |
| 12 | `Test-HeartbeatTaskHealthy` | Relê a tarefa criada e **aborta** se a repetição não for infinita. |

---

## Funções NOVAS (foram adicionadas após bugs em produção)

### ✅ Enable-BuiltinAdministratorAccount
**Motivo do bug:** Na imagem padrão do Windows 10/11 Desktop, a conta nomeada `Administrador` (`SID S-1-5-21-...-500`) vem com `Enabled=False`. O SSHD tenta logar `administrador@ip` → handshake fecha com `Connection closed by remote host` e nenhum erro útil. Foi o primeiro bug real identificado no MVP.

**Solução permanente implementada:**
```powershell
Enable-LocalUser -Name 'Administrator'
# + Set-LocalUser -Password (SecureString forte permanente)
# + PasswordNeverExpires = true
# + UserMayNotChangePassword = true
```

### ✅ Registro das Tarefas Agendadas por XML
**Motivo do bug:** a versão anterior criava o gatilho com `New-ScheduledTaskTrigger -Once` e atribuía `$trigger.Repetition.Duration = 23h59`. Dois problemas somados:

1. `Duration` de 23h59 faz a repetição **parar após ~1 dia**. Como o `-Once` estava ancorado na data da instalação, ele nunca mais disparava — sobrava só o `AtStartup`, ou seja, um heartbeat por boot.
2. No PowerShell 5.1, atribuir `$trigger.Repetition.Interval` frequentemente lança exceção. O `catch` apenas registrava um WARN e a tarefa era criada **sem repetição nenhuma**, com "sucesso".

Era a causa de as máquinas exigirem reinstalação periódica do script.

**Solução permanente implementada:** registro via `Register-ScheduledTask -Xml`, com `<Repetition>` **sem** `<Duration>` (= infinito), fallback para `schtasks.exe /XML` (arquivo em UTF-16) e verificação obrigatória do resultado real após o registro.

### ✅ Set-SshdDefaultShell
**Motivo do bug:** Ansible envia `ansible_shell_type=powershell` e `ansible_shell_executable=powershell.exe`, mas o SSHD responde invocando `%COMSPEC%` (CMD.exe). O parsing de variáveis e módulos Ansible Windows para de funcionar.

**Solução permanente implementada (Registry):**
```
Key:   HKLM:\SOFTWARE\OpenSSH
Value: DefaultShell = C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe
Value: DefaultShellCommandArguments = -NoProfile -NonInteractive -ExecutionPolicy Bypass -
Value: DefaultShellEscapeArguments = 0 (DWORD)
```
Seguido de `Restart-Service sshd -Force`.

---

## Persistência Local na Máquina

Todos os arquivos em `C:\ProgramData\SyncLab\` (hidden + system):

| Caminho | Descrição | ACL |
|---------|-----------|-----|
| `machine.json` | `{ machine_uuid: "...", registered_at: "...", server: "http://..." }` | NT AUTHORITY\SYSTEM FULL; Administradores FULL |
| `admin_credential.xml` | Senha BUILTIN Administrador encryptada via DPAPI da conta SYSTEM. | SYSTEM ONLY |
| `SyncLab-Agent.ps1` | Agente (as duas Scheduled Tasks executam este arquivo) | NT AUTHORITY\SYSTEM FULL; Administradores FULL |
| `tasks\*.xml` | Definição XML das tarefas; origem do auto-reparo | SYSTEM FULL |
| `state.json` | `{ last_success, last_ip, last_status, consecutive_failures }` | HERDADO |
| `logs\` | Logs mensais de Setup e Agente (rotação de 14 dias) | HERDADO |

**Cleanup para reset:** Script raiz `Cleanup.ps1` na pasta do projeto → para `sshd` + Scheduled Task, aplica ACLs leaf-first, apaga ou renomeia `C:\ProgramData\SyncLab` para `SyncLab_OLD_timestamp` se houver handle aberto. Também limpa `administrators_authorized_keys`.

---

## Scheduled Tasks (criadas no final)

```
Nome:        SyncLab.Heartbeat
Conta:       S-1-5-18 (SYSTEM por SID — imune ao idioma do Windows)
Triggers:    1) BootTrigger   + repetição PT2M INFINITA (sem Duration)
             2) TimeTrigger   + repetição PT2M INFINITA (sem Duration)
             3) LogonTrigger  (qualquer usuário)
             4) EventTrigger  (NetworkProfile/Operational ID 10000 — troca de rede/IP)
Ação:        powershell.exe -ExecutionPolicy Bypass -NoProfile -NonInteractive
             -WindowStyle Hidden -File "C:\ProgramData\SyncLab\SyncLab-Agent.ps1" -Mode Heartbeat
RunLevel:    HighestAvailable
Settings:    MultipleInstancesPolicy=IgnoreNew, StartWhenAvailable=true,
             RestartOnFailure (PT1M x3), ExecutionTimeLimit=PT5M

Nome:        SyncLab.Watchdog
Conta:       S-1-5-18
Triggers:    1) BootTrigger (delay PT2M)
             2) CalendarTrigger diário às 03:00
Ação:        mesmo agente, -Mode Watchdog
```

**Reparo mútuo:** toda execução do agente reafirma as duas tarefas. Apagar qualquer uma delas é corrigido pela outra em até 2 minutos, sem reexecutar o Setup.

---

## Tratamento de Erros (confirmado na prática)

O Setup interrompe com RC ≠ 0 e mensagem de erro clara **somente** nestes casos:
1. Não conseguiu privileges de Administrador após auto-elevação.
2. OpenSSH Capability não instalou (Windows Update Services desligado).
3. Não conseguiu falar com a API `/machines/register` (3 tentativas com backoff exponencial de 5/10/30s).
4. Não gravou `machine.json` em C:\ProgramData\SyncLab (permissões).

Todas as outras etapas são **retry-safe** (reatribui ACL, restarta serviços, etc.) — rodar o Setup 2x não corrompe nada.

---

## Requisitos Não Funcionais (FINAL)

- **Idempotência total:** Execução repetida do SyncLab-Setup.ps1 em uma máquina já configurada deve durar < 10 segundos e não gerar novos registros (o upsert por UUID/MAC garante isso).
- **Tempo de primeira execução:** < 2 minutos em rede laboratório (cableada), incluindo download do OpenSSH capability.
- **Compatibilidade:** Windows 10 21H2+, Windows 11 22H2+. PowerShell 5.1 (Desktop). **Não requer PowerShell 7+** — justamente para não exigir pré-instalação nada além do que vem no Windows.
- **Resiliência:** Se a API estiver fora no momento do Setup, o Setup **não corrompe** e pode ser re-executado depois que a API voltar.
- **Segurança local:** Arquivos sensíveis (`machine.json`, chave credencial XML) só SYSTEM e Administradores podem ler.

---

## Critérios de Aceite FINAL de Bootstrap (Real)

### CA-BOOT-001
Depois de rodar Setup como Administrador uma única vez, as tarefas `SyncLab.Heartbeat` e `SyncLab.Watchdog` existem e estão **Ready to run** (não desabilitadas).

### CA-BOOT-001b
`(Get-ScheduledTask 'SyncLab.Heartbeat').Triggers.Repetition` retorna `Interval=PT2M` e `Duration` **vazio**. Um `Duration` preenchido reprova o critério: significa que a repetição vai expirar e a máquina voltará a exigir reinstalação.

### CA-BOOT-002
Regedit mostra `DefaultShell = powershell.exe` em `HKLM:\SOFTWARE\OpenSSH`.

### CA-BOOT-003
`Get-LocalUser -Name 'Administrador' | Select Enabled` retorna `Enabled=True`.

### CA-BOOT-004
`Get-Service sshd` → Status = Running; StartType = Automatic.

### CA-BOOT-005
`Test-Path C:\ProgramData\SyncLab\machine.json` retorna True; JSON parseável; `machine_uuid` é um UUID v4 válido.

### CA-BOOT-006
Do servidor, consegue rodar:
```
ansible -i inventory.yml all --limit <MACHINE_UUID> -m raw -a "Write-Output synclab-ping-ok"
```
e recebe de volta `synclab-ping-ok` em stderr/stdout (exit_code 0 ou 4 com PLAY RECAP).
