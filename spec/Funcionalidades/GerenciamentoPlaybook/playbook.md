# Playbook Dinâmico — Templates por Método e Exemplo Completo

Este documento descreve **a estrutura do YAML gerado** pelo `DynamicPlaybookGenerator` a partir de uma lista de ferramentas do SQLite. Os blocos a seguir são templates de referência — o Python gera texto equivalente em runtime.

---

## Índice
1. [Regras do cabeçalho](#1-cabeçalho-do-playbook)
2. [Método 0 · Chocolatey (Fixo, Ordem 0 — sempre primeiro)](#2-bloco-chocolatey-fixo-ordem-0)
3. [Método 1 · Chocolatey pacote genérico](#3-bloco-chocolatey-pacote-genérico-ordem--1)
4. [Método 2 · ZIP Portable](#4-bloco-zip-portable)
5. [Método 3 · MSI](#5-bloco-msi)
6. [Método 4 · EXE / Script](#6-bloco-exe--script)
7. [Exemplo Playbook Completo](#7-exemplo-de-playbook-completo-gerado)
8. [Variáveis de Ambiente e PATH](#8-variáveis-de-ambiente-e-path)
9. [Task de Validação Final por Ferramenta (Sempre obrigatória)](#9-task-de-validação-final-por-ferramenta)
10. [Regras anti-falha do YAML](#10-regras-anti-falha-do-yaml)

---

## 1. Cabeçalho do Playbook

Sempre assim (o prefixo é comentado com metadados de auditoria):

```yaml
# ------------------------------------------------------------------------------
# Playbook DINÂMICO SyncLab
# Usuário: user_id=1  Máquina alvo: 4a98c43a-9Fa1-4053-9bc8-078dfaf320ac
# Gerado em: 2026-08-27T20:10:05Z
# Ferramentas ativadas: 3   Tasks totais: 18
# NÃO EDITAR MANUALMENTE — este arquivo é regerado em cada sincronia.
# ------------------------------------------------------------------------------

- name: SyncLab · Perfil dinâmico do usuário
  hosts: all
  gather_facts: true
  vars:
    synclab_user_id: 1
    synclab_machine_uuid: 4a98c43a-9Fa1-4053-9bc8-078dfaf320ac
  tasks:
    # ... tasks das ferramentas, na ordem order ASC
```

---

## 2. Bloco Chocolatey Fixo (Ordem 0)

**Mesmo tasks do `default_profile.yml` atual** — mantidos intactos por serem os mais testados do MVP. Eles têm fallback cascata:

1. `install.ps1` oficial.
2. Fallback: GitHub ZIP portable.
3. Registro HKLM `ChocolateyInstall`.
4. PATH Machine com `C:\ProgramData\chocolatey\bin`.
5. Validação `Test-Path` + `& $choco --version`.

> **NÃO** reescrever essas tasks no MVP. Elas são referenciadas no Python como `_CHOCOLATEY_INSTALL_BLOCK_TASKS`.

---

## 3. Bloco Chocolatey · Pacote genérico (Ordem ≥ 1)

Usado quando a ferramenta tem `install_method=chocolatey` + `package_name=python311`.

```yaml
# ---- Bloco · Python 3.11 (ordem 1) via Chocolatey
- name: [1] Instalar Python 3.11 via Chocolatey (v3.11.8)
  win_chocolatey:
    name: python311
    state: present
    version: "3.11.8"
    ignore_checksums: true
  register: synclab_choco_python311
  failed_when: >
    synclab_choco_python311.rc is defined and
    synclab_choco_python311.rc not in (0, 2)

- name: [1] Atualizar PATH Machine para Python 3.11
  win_path:
    scope: machine
    state: present
    elements:
      - "C:\\Python311\\Scripts"
      - "C:\\Python311"
  when: "'C:\\Python311\\Scripts' not in ansible_env.PATH or 'C:\\Python311' not in ansible_env.PATH or ansible_env.PATH is not defined"

- name: [1] Variável de ambiente PIP_DEFAULT_TIMEOUT
  win_environment:
    name: PIP_DEFAULT_TIMEOUT
    value: "60"
    level: Machine
  register: synclab_env_python311_PIP_DEFAULT_TIMEOUT
  changed_when: synclab_env_python311_PIP_DEFAULT_TIMEOUT.changed

# -------------- VALIDAÇÃO (igual para todos os métodos)
- name: [1] Validar Python 3.11 (caminho completo python.exe)
  win_stat:
    path: "C:\\Python311\\python.exe"
  register: synclab_binstat_python311

- name: [1] Checar existência do binário de Python 3.11
  assert:
    that:
      - synclab_binstat_python311.stat.exists
    fail_msg: >-
      Python 3.11 falhou: binário não encontrado no caminho esperado
      (C:\Python311\python.exe).

- name: [1] Verificar versão de Python 3.11 via caminho completo
  win_command:
    cmd: "\"C:\\Python311\\python.exe\" --version"
  register: synclab_binvers_python311
  changed_when: false
  failed_when: >
    synclab_binvers_python311.rc is defined and
    synclab_binvers_python311.rc != 0
```

---

## 4. Bloco ZIP Portable

Usado quando `install_method=zip` (ex: Java 19 OpenJDK).

```yaml
# ---- Bloco · Java 19 OpenJDK (ordem 2) ZIP portable
- name: [2] Criar pasta de destino para Java 19 OpenJDK
  win_file:
    path: "C:\\Java\\jdk-19.0.2"
    state: directory

- name: [2] Baixar ZIP de Java 19 OpenJDK
  win_get_url:
    url: "https://download.java.net/java/GA/jdk19.0.2/fd0341f8c85248e5a1c2efcbd2acb54f/7/GPL/openjdk-19.0.2_windows-x64_bin.zip"
    dest: "%TEMP%\\synclab_openjdk19.zip"
    force: no
  register: synclab_download_openjdk19

- name: [2] Extrair ZIP Java 19 OpenJDK
  win_unzip:
    src: "{{ synclab_download_openjdk19.dest }}"
    dest: "C:\\Java\\jdk-19.0.2"
    creates: "C:\\Java\\jdk-19.0.2\\bin\\java.exe"

- name: [2] Atualizar PATH Machine para Java 19 OpenJDK
  win_path:
    scope: machine
    state: present
    elements:
      - "C:\\Java\\jdk-19.0.2\\bin"
      - "C:\\Java\\jdk-19.0.2"
  when: "'C:\\Java\\jdk-19.0.2\\bin' not in ansible_env.PATH or ...or ansible_env.PATH is not defined"

- name: [2] Variável de ambiente JAVA_HOME
  win_environment:
    name: JAVA_HOME
    value: "C:\\Java\\jdk-19.0.2"
    level: Machine
  register: synclab_env_openjdk19_JAVA_HOME
  changed_when: synclab_env_openjdk19_JAVA_HOME.changed

# validação igual ao exemplo anterior
```

### Fallback Java 19 (extra)
Se a ferramenta for `name=openjdk19` e método=chocolatey, **adiciona-se as tasks de 8 tentativas de pacote antes** (conforme RF do projeto):

```yaml
# fallback #1 microsoft-openjdk19
- win_chocolatey: name=microsoft-openjdk19 ignore_errors=True
# fallback #2 microsoft-jdk19 ...
# ...
# fallback #8 zulu17
```

---

## 5. Bloco MSI

Usado quando `install_method=msi` (ex: Node.js MSI, VS Code System Installer, etc).

```yaml
# ---- Bloco · Node.js (ordem 3) MSI
- name: [3] Criar pasta INSTALLDIR para Node.js
  win_file:
    path: "C:\\Program Files\\nodejs"
    state: directory

- name: [3] Baixar MSI Node.js
  win_get_url:
    url: "https://nodejs.org/dist/v20.11.1/node-v20.11.1-x64.msi"
    dest: "%TEMP%\\synclab_nodejs.msi"
    force: no
  register: synclab_msi_dl_nodejs

- name: [3] Instalar MSI Node.js
  win_package:
    path: "{{ synclab_msi_dl_nodejs.dest }}"
    state: present
    arguments: >-
      /quiet /norestart ALLUSERS=1
      INSTALLDIR="C:\Program Files\nodejs"
      INSTALLLOCATION="C:\Program Files\nodejs"
      TARGETDIR="C:\Program Files\nodejs"
    expected_return_code: [0, 3010]

# PATH + Env vars + validação (idem exemplos)
```

> **Dica**: `expected_return_code: [0, 3010]` é importante. O 3010 significa *"sucesso, mas precisa de reboot"* — aceitamos no MVP, não reiniciamos.

---

## 6. Bloco EXE / Script

Usado quando `install_method=exe` (instaladores genéricos `.exe` ou scripts `.ps1` diferentes do Chocolatey).

```yaml
# ---- Bloco · 7-Zip (ordem 4) EXE/Script
- name: [4] Baixar executável / script de 7-Zip
  win_get_url:
    url: "https://www.7-zip.org/a/7z2301-x64.exe"
    dest: "%TEMP%\\synclab_7zip.exe"
    force: no
  register: synclab_exe_dl_7zip

- name: [4] Executar instalador 7-Zip
  win_package:
    path: "{{ synclab_exe_dl_7zip.dest }}"
    state: present
    arguments: /S /norestart
    expected_return_code: [0, 3010]
  ignore_errors: false

# PATH + Env vars + validação (idem)
```

---

## 7. Exemplo de Playbook Completo (gerado)

Para um usuário que ativou:
- 0 · Chocolatey (fixo)
- 1 · Python 3.11 · chocolatey
- 2 · Java 19 · zip
- 3 · Git · chocolatey

O arquivo final:
```yaml
# header ...
- name: SyncLab · Perfil dinâmico ...
  hosts: all
  gather_facts: true
  vars:
    synclab_user_id: 1
    synclab_machine_uuid: "..."
  tasks:
    # bloco Chocolatey (fixo) ................................... 8 tasks
    # bloco Python 3.11 (choco + PATH + env + validação) ....... 6 tasks
    # bloco Java 19 (mkdir + dl + unzip + path + env + validação) 7 tasks
    # bloco Git (choco + PATH + validação) ...................... 5 tasks
    #
    # TOTAL ≈ 26 tasks
```

---

## 8. Variáveis de Ambiente e PATH

Para cada `env_var` na ferramenta:
1. Uma task `win_environment` define a variável.
2. Se `add_to_path=True`, o **valor** da variável entra também na task `win_path` correspondente. **Atenção**: normalmente `JAVA_HOME` aponta para a raiz, e é `%JAVA_HOME%\bin` que deve entrar no PATH — por isso a heurística do Python no generator append both `env.value` e `env.value\bin`.

---

## 9. Task de Validação Final por Ferramenta

**SEMPRE** 3 tasks no final de cada ferramenta:
1. `win_stat` em `{{ binary_path }}` → checa existência física do arquivo.
2. `assert` que falha explicitamente se não existe (mensagem amigável).
3. `win_command: "{{ full_binary_path }}" --version` → valida que roda sem CommandNotFoundException. `changed_when=false`, `failed_when=rc != 0`.

Isso evita o bug clássico em Windows: **"eu instalei o MSI, mas o Ansible abriu o PowerShell ANTES do PATH ser atualizado no registry e CommandNotFoundException é lançada embora o arquivo exista"**. Como usamos caminho completo, não depende mais do PATH do shell Ansible.

---

## 10. Regras anti-falha do YAML

Do `Lesson Learned` do projeto:
- Nunca usar `\b` caractere ASCII 8 de backspace. O método `_write_safe()` remove chars < ord 32.
- Não concatenar paths Windows em Python com f-strings: use `Path(str) / "bin" → str(...)` depois escape.
- Aspas duplas em valores YAML quando contêm `\`, espaços ou pontos-e-vírgulas.
- Para `win_command: cmd:` use aspas internamente:
  - **Certo**: `cmd: "\"C:\\Java\\jdk-19\\bin\\java.exe\" -version"`
  - **Errado**: `cmd: C:\Java\jdk-19\bin\java.exe -version` (falha se paths com espaço)
- Expected return codes sempre `[0, 3010]` para instaladores Windows.
- `ignore_checksums: true` no `win_chocolatey` (MUI frequente em pacotes antigos; aceitamos trade-off no MVP).
- `when:` no `win_path` para não gerar `changed` a cada sincronia (idempotência).

---

## 11. Como validar manualmente o YAML

Antes de disparar para Ansible real, gere o arquivo localmente e rode (no container ou na VM do Ansible):

```bash
# syntax check
ansible-playbook --syntax-check user_1_machine_uuid_20260827-201005.yml

# dry run --check --diff (opcional)
ansible-playbook -i inventory.yml \
  --limit 4a98c43a-9Fa1-4053-9bc8-078dfaf320ac \
  --check --diff \
  user_1_machine_uuid_20260827-201005.yml
```

Se o syntax check passar, a maioria dos bugs do YAML já está evitada.
