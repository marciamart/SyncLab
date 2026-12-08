# Conexão entre Máquina e Nuvem (SPEC FINAL ATUALIZADO 2026-08-11)

## Objetivo

Permitir que um computador Windows do laboratório seja integrado à infraestrutura do SyncLab, tornando-o **100% apto** para ser gerenciado remotamente pelo Ansible, usando o **SSH nativo do Windows** com PowerShell 5.1 como shell padrão.

A funcionalidade prepara **automaticamente** a máquina para a comunicação segura, registra suas informações na API e mantém o inventário atualizado via Heartbeat periódico. Tudo com **mínima intervenção do técnico** (executar o `SyncLab-Setup.ps1` como Administrador uma única vez).

---

## Contexto (ATUALIZADO)

O SyncLab usa Ansible *agentless*. Antes do primeiro `ansible-playbook` rodar, **4 coisas** precisam estar ok na máquina Windows:

1. **OpenSSH Server** instalado e serviço inicializando automático.
2. **BUILTIN Conta `Administrador`** HABILITADA (no Windows 10/11 Desktop ela vem `Enabled=False` por padrão — isso foi um bug real que encerrava a conexão SSH handshake sem explicação → RC `ssh_exchange_identification: Connection closed by remote host`).
3. **PowerShell como DefaultShell do SSHD** (Registry `HKLM:\SOFTWARE\OpenSSH\DefaultShell = powershell.exe`), pois o Ansible executa `win_shell` com `ansible_shell_type=powershell`.
4. **Chave pública Ed25519 do servidor** copiada em `C:\ProgramData\ssh\administrators_authorized_keys`.

**Somente após as 4 etapas acima** o Ansible consegue rodar a sincronização (e chegar nos 100% com Java 19 instalado de verdade).

---

# Atores (confirmados)

| Ator | Responsabilidade |
|------|-----------------|
| Administrador/Técnico | Executa `SyncLab-Setup.ps1` como Admin na máquina alvo. |
| Computador do Laboratório | Windows 10/11 Desktop. Recebe o Bootstrap (SSH, Admin, Registry, chave pub), registra-se na API e depois envia Heartbeats. |
| API SyncLab (FastAPI) | Registra / upserta a máquina, valida formatos, gerencia onboarding_sessions, responde Heartbeat. |
| Servidor de Automação (Ansible dentro do container synclab-backend) | Usa a chave privada Ed25519 para conectar e executar playbooks após o Bootstrap. |

---

# Requisitos Funcionais (FINAL)

## RF-001 (mantido)
O sistema disponibiliza um script PowerShell de bootstrap (`SyncLab-Setup.ps1`) responsável por toda a preparação inicial da máquina. Ele é **idempotente**: pode rodar múltiplas vezes sem causar inconsistências.

## RF-002 (mantido)
O script verifica se a máquina já foi integrada (existência de `C:\ProgramData\SyncLab\machine.json` com `machine_uuid` válido). Se sim, segue direto para Heartbeat (não reconfigura tudo de novo).

## RF-003 (ATUALIZADO)
Na primeira execução, o script executa **as 4 etapas obrigatórias** que listamos acima (OpenSSH Server, BUILTIN Administrador habilitada, DefaultShell PowerShell via Registry, chave pública do servidor em administrators_authorized_keys + ACL correta). Também cria regra de Firewall liberando porta 22 TCP inbound.

## RF-004 (mantido)
Cada máquina possui um **Machine UUID (UUID v4)** criado pela **API** (não pelo cliente) na primeira chamada de register.

## RF-005 (mantido)
O Machine UUID permanece **o mesmo** durante todo o ciclo de vida da instalação, salvo se o arquivo `machine.json` for deletado (caso em que um novo UUID será criado).

## RF-006 (mantido)
Registro da máquina na API via **`POST /api/v1/machines/register`** (prefixo `/api/v1/` obrigatório).

## RF-007 (mantido)
Heartbeat periódico (Scheduled Task do Windows disparado no logon + boot).

## RF-008 (mantido)
Mudanças de IP (DHCP) **não geram novo cadastro**. O heartbeat atualiza apenas o campo `ip` e `last_seen` do registro UUID já existente.

## RF-009 (mantido)
Servidor reconhece a máquina **pelo `machine_uuid`**.

## RF-010 (mantido)
Ao término do Setup, a máquina está apta para receber Playbooks (conectividade SSH com usuário `administrador` funcionando).

## RF-011 ✅ NOVO — Upsert Inteligente no Registro
O cliente pode **opcionalmente enviar** `machine_uuid` no body de `POST /machines/register` (lido do arquivo `C:\ProgramData\SyncLab\machine.json` da execução anterior). Nesse caso a API não cria uma nova máquina: ela faz um **UPDATE do UUID existente se houver match, ou match por MAC se o UUID foi perdido após rebuild do banco**. Isso evita duplicatas.

## RF-012 ✅ NOVO — Sessões de Onboarding (QR code demonstração TCC)
A API oferece a entidade `onboarding_sessions` (tabela SQLite) que permite:
1. Admin cria uma sessão `pending` no painel (gera QR code + `session_token`) → **`POST /api/v1/bootstrap/onboarding-sessions`**
2. Técnico executa `SyncLab-Setup.ps1 -SessionToken <token>`
3. Bootstrap ao finalizar envia **`POST /api/v1/bootstrap/onboarding-sessions/{sid}/complete`** body = `{session_token, machine_uuid}`
4. Painel detecta automaticamente conclusão e mostra "Máquina pronta → Sincronizar"
Isso melhora muito a UX na demonstração do TCC.

## RF-013 ✅ NOVO — Habilitação obrigatória da conta BUILTIN Administrador
NÃO É OPCIONAL. O Setup usa `Enable-LocalUser -Name Administrator` e define uma senha forte permanente, salva em `C:\ProgramData\SyncLab\admin_credential.xml` (DPAPI encryptada pela conta SYSTEM). Sem isso o SSH nega a conexão no Windows Desktop.

## RF-014 ✅ NOVO — DefaultShell PowerShell no Registry
O Setup executa `Set-SshdDefaultShell` que grava no registry:
```
HKLM:\SOFTWARE\OpenSSH  DefaultShell = C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe
DefaultShellCommandArguments = -NoProfile -NonInteractive -
```
Reinicia `sshd` após a alteração. Sem isso o Ansible cai no CMD e todas as variáveis `powershell` falham.

---

# Critérios de Aceite (FINAL)

### CA-001 (mantido)
Na primeira execução do SyncLab-Setup, a máquina é registrada na plataforma e recebe Machine UUID.

### CA-002 (mantido)
Machine UUID único, persistido em `C:\ProgramData\SyncLab\machine.json`.

### CA-003 (mantido)
UUID permanece inalterado após reboot e múltiplos heartbeats.

### CA-004 (mantido)
Mudanças de IP atualizam apenas o registro existente (não cria duplicatas).

### CA-005 (ATUALIZADO)
Após o bootstrap, o Ansible consegue estabelecer comunicação SSH com sucesso:
```bash
ansible -i inventory.yml all --limit <MACHINE_UUID> -m win_ping
# OU o fallback de SSH:
ansible -i inventory.yml all --limit <MACHINE_UUID> -m raw -a "Write-Output synclab-ping-ok"
```

### CA-006 (mantido)
Inventário sempre atualizado após cada Heartbeat.

### CA-007 ✅ NOVO
Após Bootstrap, o **reg query HKLM\SOFTWARE\OpenSSH /v DefaultShell** retorna PowerShell.

### CA-008 ✅ NOVO
Após Bootstrap, o cmdlet `Get-LocalUser -Name Administrator` retorna `Enabled = True`.

---

# Fora do Escopo (igual — sem alterações)

- Instalação de softwares do laboratório → módulo de Sincronização.
- Atualização de aplicativos.
- Sincronização de arquivos.
- Execução de Playbooks no registro/heartbeat.
- Monitoramento em tempo real de uso CPU/RAM/Disco.
- Execução contínua de agente tipo Puppet/Salt (agentless).

---

# Notas Técnicas (FINAL, fiel ao SyncLab-Setup.ps1)

- Compatibilidade inicial: **Windows 10 Pro, Windows 11 Pro (Desktop).** Windows Server testado em laboratório, mas sem suporte oficial no MVP.
- Gerenciamento remoto via **SSH + PowerShell 5.1**. WinRM/PSRP disponível como futuro fallback se necessário.
- Server gera Machine UUID no primeiro registro; cliente pode também enviar UUID para upsert.
- Persistência SQLite 3.40+ via `sqlite3` biblioteca padrão Python 3.10.
- Comunicação API REST via HTTP (MVP) / HTTPS (produção).
- `SyncLab-Setup.ps1` é idempotente. Para resetar a máquina existe o script `Cleanup.ps1` na raiz do projeto, que para serviços, remove ACLs travadas, e apaga/renomeia `C:\ProgramData\SyncLab` para `SyncLab_OLD_timestamp` se houver handles abertos.
