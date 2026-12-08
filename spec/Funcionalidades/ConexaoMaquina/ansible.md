# Integração com o Ansible

## Objetivo

Definir como o SyncLab utilizará o Ansible para realizar o gerenciamento remoto das máquinas cadastradas na plataforma.

O Ansible será o responsável pela execução de Playbooks administrativos utilizando conexão SSH.

Nenhuma configuração será realizada diretamente pelo Backend.

---

# Contexto

Após o Bootstrap preparar uma máquina e registrá-la no sistema, ela estará apta para receber comandos remotos.

Sempre que um administrador iniciar uma sincronização, o Backend utilizará o inventário armazenado no SQLite para gerar dinamicamente o inventário do Ansible.

---

# Arquitetura

```
SQLite

↓

Inventory Generator

↓

Inventory YAML

↓

Ansible

↓

SSH

↓

Máquina
```

---

# Inventário

O inventário não deverá ser mantido manualmente.

Ele será gerado automaticamente a partir das informações persistidas no banco de dados.

Cada máquina cadastrada será convertida em um host do inventário.

---

# Estrutura Esperada

```yaml
all:
  hosts:

    LAB-PC-01:

      ansible_host: 10.0.12.15

      ansible_user: administrador

      ansible_connection: ssh
```

---

# Fonte dos Dados

As seguintes informações deverão ser obtidas do SQLite:

- Hostname
- Endereço IP
- Status
- Machine UUID

---

# Atualização do Inventário

O inventário deverá ser reconstruído sempre que:

- Uma nova máquina for registrada.
- Um endereço IP for alterado.
- Uma máquina for removida.
- Um administrador iniciar uma sincronização.

---

# Execução dos Playbooks

O Backend deverá ser responsável por iniciar os Playbooks.

Exemplo:

```
ansible-playbook playbooks/install.yml
```

O usuário nunca executará comandos diretamente.

---

# Comunicação

A comunicação ocorrerá exclusivamente via SSH.

Cada execução seguirá o fluxo:

1. Abrir conexão SSH.
2. Autenticar utilizando chave pública.
3. Executar o Playbook.
4. Receber o resultado.
5. Encerrar a conexão.

Nenhuma conexão persistente deverá permanecer aberta.

---

# Falhas

Caso a conexão não seja possível:

- Registrar erro.
- Atualizar status da máquina.
- Informar ao usuário.
- Encerrar a execução.

---

# Logs

Toda execução deverá gerar informações contendo:

- Data
- Máquina
- Playbook
- Resultado
- Tempo de execução

Os logs serão utilizados futuramente pelo módulo de auditoria.

---

# Segurança

O Ansible utilizará autenticação baseada em chaves SSH.

Nenhuma senha será armazenada no sistema.

A chave privada permanecerá exclusivamente no servidor.

---

# Critérios de Aceite

CA-001

Toda máquina registrada deverá aparecer no inventário.

---

CA-002

Mudanças de IP deverão refletir automaticamente no inventário.

---

CA-003

O Ansible deverá conseguir estabelecer conexão SSH com máquinas aptas.

---

CA-004

Após a execução dos Playbooks a conexão deverá ser encerrada.

---

CA-005

Todas as execuções deverão possuir registro de log.