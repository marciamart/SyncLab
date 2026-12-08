# Integração com o Ansible (Sincronização)

## Objetivo

Definir, **de forma fiel ao código-fonte atual**, como o SyncLab utiliza o Ansible para sincronizar cada máquina do laboratório, incluindo: comando efetivamente executado, caminhos de arquivo, tratamento de exit codes e diagnóstico inteligente quando há falha.

O Ansible executa o playbook `default_profile.yml` (detalhado em `playbook.md`) e usa **conexão SSH nativa para Windows** (não WinRM/PSRP no MVP) com shell PowerShell como DefaultShell do `sshd.exe`.

---

## Fluxo Geral COMPLETO (SyncService → Ansible)

```
Usuário clica "Sincronizar Máquina" no Frontend
        ↓
  POST /sync/start { machine_uuid }
        ↓
  SyncService.start_sync_for_machine(machine_uuid)
        ├─ 0% waiting ── cria sync_job (uuid + status=waiting)
        ├─ 10% validacao_maquina ── bootstrap, heartbeat, ansible_ready, sem sync running
        ├─ 22% inventory_refresh ── INVENTORY_REGENERADO ANTES DO PLAYBOOK SEMPRE
        │   └─ write_inventory() lê SQLite → /srv/data/inventory/inventory.yml
        │   └─ inventory_info = ansible-inventory --host <machine_uuid> (pré-valida se inventário OK)
        │   └─ progress 22 → 25
        ├─ 35% playbook ── chama AnsibleRunner.run_playbook_for_machine()
        │   └─ comando (abaixo) em subprocess.Popen
        │   └─ progress sobe de 35 → 65 → 75 → 85 → 90 conforme tasks
        │   └─ _summary_from_result() interpreta exit_code e PLAY RECAP
        ├─ 90% processando_resultado ── parsea stdout, extrai diagnostico
        └─ 100% completed / failed ── salva sync_job com started_at, finished_at, execution_time
```

---

## Estrutura REAL do Inventário (inventory.yml)

Gerado pelo `Inventory Generator` em [app/inventory/generator.py](file:///c:/Users/Márcia%20Martins/OneDrive/Desktop/UFC/TCC/projeto/vm-connect-api/app/inventory/generator.py).
**A chave HOST de cada máquina é o MACHINE_UUID (não o hostname).** Isso resolveu o bug do `exit_code=4 No hosts matched`.

```yaml
all:
  hosts:
    <MACHINE_UUID>:
      ansible_host: <IP REAL DA MAQUINA>
      ansible_user: administrador
      ansible_connection: ssh
      ansible_port: 22
      ansible_ssh_private_key_file: /srv/data/ssh/synclab_ed25519
      ansible_shell_type: powershell
      ansible_shell_executable: C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe
      ansible_ssh_extra_args: -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o IdentitiesOnly=yes
```

### Porque UUID e não hostname?
O Ansible aplica `--limit <limit_alias>` filtrando pelo nome do host. Se usássemos hostname, caracteres como `LAB-PC-01.lan` vs `LAB-PC-01` não fariam match 100%. Com UUID o match é perfeito.

---

## Comando EXATO que o Backend executa

O módulo `AnsibleRunner` em [app/ansible/runner.py](file:///c:/Users/Márcia%20Martins/OneDrive/Desktop/UFC/TCC/projeto/vm-connect-api/app/ansible/runner.py) monta:

```bash
ANSIBLE_FORCE_COLOR=0  \
ANSIBLE_HOST_KEY_CHECKING=False  \
SYNCLAB_DB_DIR=/srv/data/db  \
SYNCLAB_DB_FILE=/srv/data/db/app.db  \
PYTHONPATH=/opt/app/vm-connect-api \
  /opt/venv/bin/ansible-playbook \
    --inventory  /srv/data/inventory/inventory.yml \
    --limit      <MACHINE_UUID> \
    --private-key /srv/data/ssh/synclab_ed25519 \
    --extra-vars "machine_uuid=<MACHINE_UUID>" \
    /srv/data/playbooks/default_profile.yml
```

Não há uso de `ansible.cfg`. Não há `--forks` (default 5). `--become` NÃO é usado (o usuário `administrador` já é Local Admin na máquina Windows graças ao `Enable-BuiltinAdministratorAccount` do `SyncLab-Setup.ps1`).

---

## Caminhos de Arquivo (no container synclab-backend)

Tudo fica montado em volumes Docker nomeados (`synclab-<volume>`), que NÃO SÃO APAGADOS com `docker compose down` (por isso é preciso apagar volumes explicitamente ao resetar ambiente):

| Volume Docker | Caminho interno | Conteúdo |
|---------------|-----------------|----------|
| `synclab-playbooks` | `/srv/data/playbooks/` | `default_profile.yml`, `ping_all.yml` |
| `synclab-inventory` | `/srv/data/inventory/` | `inventory.yml` (gerado sempre) |
| `synclab-ssh` | `/srv/data/ssh/` | `synclab_ed25519` (privada, chmod 600) + `synclab_ed25519.pub` |
| `synclab-database` | `/srv/data/db/` | `app.db` (SQLite) |
| `synclab-logs` | `/srv/data/logs/ansible/` | stdout por execução (quando `ANSIBLE_LOG_PATH` configurado) |

---

## Regras do Limit (Pré-validação de Inventário) — Resolve exit_code=4

Antes de chamar `ansible-playbook`, o SyncService executa um **pré-check** para garantir que a máquina realmente exista no inventário. Se falhar, **não executa playbook** e retorna `status=failed` com diagnóstico claro:

```bash
/opt/venv/bin/ansible-inventory \
  -i /srv/data/inventory/inventory.yml \
  --host <MACHINE_UUID>
```

### exit_code=4 — Diagnóstico diferenciado (foi implementado)

O Ansible retorna exit code 4 em DOIS cenários completamente diferentes:

| Cenário | Tem `PLAY RECAP` no stdout? | Diagnóstico que o SyncService exibe |
|---------|------------------------------|-------------------------------------|
| Inventário vazio / host não encontrado (ANTIGO BUG 95%) | ❌ NÃO | `diagnostico=exit_code=4_inventario_hosts_nao_encontrados` |
| Falha de tarefa DENTRO do playbook (ex.: pacote não encontrado) | ✅ SIM | `diagnostico=exit_code=4_tarefa_falhou_play_recap_existe` + `tarefa_falhou=TASK[...]` + `erro_tarefa=...` |

Essa lógica está em [_summary_from_result()](file:///c:/Users/Márcia%20Martins/OneDrive/Desktop/UFC/TCC/projeto/vm-connect-api/app/sync/service.py#L147-L260).

---

## Ping Dual (Conectividade SSH e WinRM)

A **primeira TASK** do playbook não usa `win_ping` diretamente. Porque `win_ping` do `ansible.windows` não funciona sobre conexão SSH — ele requer PSRP/WinRM.

Solução implementada: **duplo fallback**:
```yaml
# task block 1: tenta win_ping (funciona se conexão for WinRM)
# block 2: se falhou, roda `raw: Write-Output synclab-ping-ok` (funciona em SSH)
```
Ambos com `ignore_errors: true + failed_when: false`. Resultado: conectividade é validada **sempre**, não importa o tipo de transporte.

---

## Progresso Calculado (não por quantidade de tasks)

O SyncService NÃO conta tasks e divide por N. Ele usa **checkpoints de estágio**, definidos em `service.py`:

| Evento | % |
|--------|---|
| `waiting` (criado sync_job) | 0 |
| validação da máquina OK | 10 |
| inventário regenerado + pré-check `ansible-inventory --host` OK | 25 |
| Ansible começou a rodar (start_time obtido) | 35 |
| Parseou TASK `Instalar Chocolatey` no stdout | 50 |
| Parseou TASK `Instalar Java 19` no stdout | 65 |
| Parseou TASK `Definir JAVA_HOME` ou `Validacao final` | 85 |
| Recebeu PLAY RECAP | 90 |
| Ansible encerrou rc=0 | 100 |
| Ansible encerrou rc≠0 | fica em 90 com status `failed` |

---

## Tratamento de Falhas — O que é registrado no sync_job.logs

O campo `logs` (TEXT no SQLite) contém **um resumo estruturado**:

```
sync_uuid=...
exit_code=4
play_recap_encontrado=1
ok=8 changed=3 unreachable=0 failed=0
tarefa_falhou=TASK [Instalar Java 19 via Chocolatey (multiplos pacotes fallback)]
erro_tarefa=WARNING  Chocolatey repository outdated
diagnostico=exit_code=4_tarefa_falhou_play_recap_existe
stdout_tail=... (últimas 200 linhas do ansible stdout)
```

Isso permite ao Frontend exibir o passo exato que quebrou (se existir).

---

## Segurança Ansible (Confirmada)

- ✅ Nenhuma senha armazenada. Tudo é chave SSH Ed25519.
- ✅ Chave privada tem `chmod 600` dentro do container (volume `synclab-ssh`).
- ✅ `StrictHostKeyChecking=no + UserKnownHostsFile=/dev/null` para a primeira conexão (MVP — laboratório interno).
- ✅ Usuário remoto `administrador` = BUILTIN Administrador (habilitado no `SyncLab-Setup.ps1`).
- ✅ Nenhum comando Ansible é acessível diretamente do Frontend.

---

## Critérios de Aceite (FINAL, atualizados)

### CA-001 — Inventário sempre fresco
Antes de CADA playbook rodar, o `write_inventory()` é invocado e seu resultado é validado por `ansible-inventory --host`.

### CA-002 — Transporte SSH
99% das conexões MVP são SSH com DefaultShell PowerShell (registry `HKLM:\SOFTWARE\OpenSSH\DefaultShell = C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe`).

### CA-003 — Limit por UUID
O comando de playbook sempre `--limit <MACHINE_UUID>`, NÃO por hostname. Nunca sincroniza máquina errada.

### CA-004 — Idempotência + Fallbacks
Nenhuma task de rede (downloads, repositórios) faz o playbook inteiro falhar. Se Chocolatey cair, Java ainda é instalado via ZIP direto (definido em `playbook.md`).

### CA-005 — Diagnóstico em caso de erro
Se exit_code ≠ 0, o Frontend recebe EXATAMENTE o nome da tarefa que falhou (`tarefa_falhou`) e um resumo de diagnóstico.
