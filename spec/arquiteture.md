# Architecture

## Visão Geral

O SyncLab é uma plataforma para gerenciamento e sincronização automatizada de laboratórios de informática, desenvolvida para auxiliar a equipe de Tecnologia da Informação (TI) na administração dos computadores institucionais. A solução utiliza conceitos de Infraestrutura como Código (Infrastructure as Code - IaC) para automatizar tarefas de configuração, instalação de softwares, atualização de ambientes e monitoramento das máquinas, reduzindo a necessidade de intervenções manuais e garantindo maior padronização dos laboratórios.

A arquitetura foi projetada seguindo uma abordagem modular, separando responsabilidades entre interface administrativa, aplicação, automação e infraestrutura. Essa divisão facilita a manutenção, evolução do sistema e escalabilidade da solução, permitindo que novos componentes sejam incorporados sem impactar os demais módulos.

Toda a infraestrutura da aplicação é executada em um cluster Proxmox VE, responsável por hospedar as máquinas virtuais que compõem os serviços do sistema.

---

# Objetivos Arquiteturais

A arquitetura do SyncLab foi definida com os seguintes objetivos:

- Centralizar o gerenciamento dos computadores dos laboratórios;
- Automatizar tarefas repetitivas de configuração e manutenção;
- Garantir padronização entre os ambientes computacionais;
- Facilitar a escalabilidade para múltiplos laboratórios;
- Reduzir o esforço operacional da equipe de TI;
- Permitir evolução incremental da plataforma.

---

# Princípios Arquiteturais

A solução segue os seguintes princípios de arquitetura:

- Separação de responsabilidades;
- Arquitetura em camadas;
- Infraestrutura como Código (IaC);
- Automação agentless utilizando Ansible;
- Processos idempotentes;
- Baixo acoplamento entre componentes;
- Alta coesão entre módulos;
- Modularidade;
- Reprodutibilidade da infraestrutura;
- Utilização de tecnologias open source.

---

# Arquitetura da Solução

A arquitetura do SyncLab é composta por cinco camadas principais.

## Interface Administrativa

A Interface Administrativa representa o ponto de interação entre os administradores do laboratório e o sistema.

Seu objetivo é fornecer uma interface simples e centralizada para gerenciamento dos computadores do laboratório.

Entre suas principais funcionalidades estão:

- Visualização das máquinas cadastradas;
- Monitoramento do status das sincronizações;
- Execução de sincronizações individuais ou em lote;
- Gerenciamento dos softwares disponíveis;
- Visualização do inventário dos computadores.

Toda comunicação da interface ocorre exclusivamente por meio da API da aplicação.

---

## Backend

O Backend concentra toda a lógica de negócio do sistema.

É responsável por:

- Expor a API REST;
- Validar requisições;
- Gerenciar usuários administrativos;
- Controlar os computadores cadastrados;
- Persistir informações no banco de dados;
- Registrar logs;
- Acionar os processos de automação.

O Backend atua como intermediário entre a interface administrativa e o mecanismo de orquestração.

---

## Persistência de Dados

A camada de persistência é responsável pelo armazenamento das informações utilizadas pela aplicação.

Nesta camada são mantidos:

- Usuários administrativos;
- Computadores cadastrados;
- Endereços IP;
- Histórico de sincronizações;
- Estado atual das máquinas;
- Inventário de softwares;
- Registros de auditoria.

Durante o desenvolvimento inicial será utilizado SQLite, permitindo futura migração para PostgreSQL sem alterações significativas na arquitetura da aplicação.

---

## Camada de Automação

A camada de automação é responsável por executar todas as operações sobre os computadores do laboratório.

Essa camada utiliza o Ansible como ferramenta de orquestração, executando Playbooks responsáveis por manter as máquinas sincronizadas com o estado desejado.

Entre as operações realizadas destacam-se:

- Instalação automática de softwares;
- Atualização de dependências;
- Configuração do ambiente;
- Criação de tarefas agendadas;
- Verificação de integridade;
- Sincronização dos computadores.

A utilização do Ansible permite que todas as operações sejam reproduzíveis, seguras e idempotentes.

---

## Infraestrutura

Toda a solução é hospedada em uma infraestrutura virtualizada utilizando Proxmox VE.

O cluster é composto por servidores físicos responsáveis pela execução das máquinas virtuais utilizadas pela aplicação.

A infraestrutura hospeda os seguintes serviços:

- Interface administrativa;
- Backend;
- Banco de dados;
- Servidor de automação;
- Serviços auxiliares.

A virtualização proporciona isolamento entre componentes, melhor aproveitamento dos recursos computacionais e facilidade de manutenção.

---

# Fluxo de Funcionamento

O fluxo operacional do sistema ocorre da seguinte forma:

1. O administrador acessa a Interface Administrativa.

2. A Interface envia uma requisição para a API.

3. O Backend valida a solicitação.

4. As informações da operação são registradas no banco de dados.

5. O Backend executa o Playbook correspondente.

6. O Ansible estabelece comunicação com os computadores utilizando SSH ou WinRM.

7. Os Playbooks realizam as configurações necessárias.

8. O resultado da execução retorna para a API.

9. A Interface atualiza automaticamente o estado das máquinas para o administrador.

---

# Componentes da Infraestrutura

## Cluster Proxmox VE

Responsável pela virtualização da infraestrutura e hospedagem das máquinas virtuais da aplicação.

---

## Máquina Virtual de Gerenciamento

Responsável pela execução dos principais serviços da plataforma.

Nela são hospedados:

- Backend;
- Banco de dados;
- Ansible;
- Serviços auxiliares.

---

## Computadores do Laboratório

Correspondem às máquinas físicas utilizadas nos laboratórios da instituição.

Esses computadores constituem os alvos das automações executadas pelo Ansible, recebendo configurações, softwares e atualizações de forma centralizada.

---

# Tecnologias Utilizadas

| Camada | Tecnologia |
|---------|------------|
| Virtualização | Proxmox VE |
| Sistema Operacional | Debian |
| Backend | Python + FastAPI |
| Servidor ASGI | Uvicorn |
| Banco de Dados | SQLite |
| Automação | Ansible |
| Comunicação Remota | SSH e WinRM |
| Scripts | PowerShell e Bash |
| Frontend | HTML5, CSS3 e JavaScript |
| Controle de Versão | Git e GitHub |

---

# Escalabilidade

A arquitetura foi concebida para permitir futuras evoluções da plataforma, incluindo:

- Migração do SQLite para PostgreSQL;
- Gerenciamento de múltiplos laboratórios;
- Execução paralela de sincronizações;
- Controle de permissões por perfil de usuário;
- Integração com LDAP ou Active Directory;
- Dashboard com métricas em tempo real;
- Sistema de notificações;
- Inventário automático de hardware e software;
- Integração com ferramentas de observabilidade.

---

# Considerações Arquiteturais

O SyncLab adota uma arquitetura modular baseada na separação entre interface, aplicação, persistência, automação e infraestrutura. Essa organização favorece a manutenção do sistema, reduz o acoplamento entre componentes e possibilita a evolução incremental da plataforma.

A utilização do Ansible como mecanismo central de automação, associada à virtualização por meio do Proxmox VE, permite que o sistema mantenha ambientes computacionais consistentes, reproduzíveis e facilmente administráveis, contribuindo para a redução do esforço operacional da equipe de Tecnologia da Informação e aumentando a confiabilidade dos laboratórios institucionais.