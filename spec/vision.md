# Vision

# Sistema de Gerenciamento e Sincronização Automatizada de Laboratórios

## Visão

Desenvolver uma plataforma capaz de automatizar o provisionamento, sincronização e gerenciamento de computadores de laboratórios acadêmicos por meio de Infraestrutura como Código (Infrastructure as Code - IaC), reduzindo a necessidade de configurações manuais e garantindo que todas as máquinas permaneçam padronizadas, atualizadas e monitoradas continuamente.

O sistema atuará como uma camada de orquestração entre uma interface web, um backend de automação e ferramentas de gerenciamento remoto, permitindo que administradores mantenham dezenas ou centenas de computadores utilizando um único ponto de controle.

---

## Problema

A administração de laboratórios de informática exige que equipes de TI mantenham dezenas de computadores com configurações padronizadas, softwares atualizados e ambientes prontos para uso. Esse processo, quando realizado manualmente, demanda tempo, está sujeito a erros e dificulta a manutenção de um ambiente consistente.

Entre os principais desafios estão:

* Instalação manual de softwares em múltiplas máquinas;
* Diferenças de configuração entre computadores;
* Atualizações inconsistentes entre os equipamentos;
* Alto tempo gasto em atividades repetitivas de manutenção;
* Dificuldade em monitorar o estado das máquinas;
* Lentidão na preparação ou recuperação de computadores.


---

# Objetivo

Construir uma solução centralizada que permita:

* Automatizar o processo de configuração de computadores;
* Sincronizar softwares e configurações entre máquinas;
* Executar instalações de forma remota;
* Monitorar continuamente o estado dos computadores;
* Garantir que todas as máquinas permaneçam em conformidade com a configuração definida pelo administrador.

---

## Público-Alvo

O sistema é destinado aos responsáveis pela administração da infraestrutura dos laboratórios de informática da instituição, incluindo:

* Técnicos de laboratório;
* Administradores de infraestrutura;
* Equipes de Tecnologia da Informação (TI);
* Professores ou servidores responsáveis pelos laboratórios.

Os computadores dos laboratórios são os alvos da automação, porém **os alunos não interagem diretamente com o sistema**. Todas as operações de configuração, sincronização e monitoramento são realizadas pelos administradores por meio da interface web e da camada de automação.


---

# Proposta de Valor

A plataforma reduz significativamente o esforço operacional necessário para administrar laboratórios de informática ao substituir procedimentos manuais por processos automatizados, reproduzíveis e idempotentes.

Entre os principais benefícios estão:

* Padronização dos ambientes;
* Redução do tempo de configuração;
* Facilidade de manutenção;
* Escalabilidade;
* Maior confiabilidade operacional;
* Monitoramento centralizado.

---

# Arquitetura Geral

A solução é composta por cinco camadas principais:

1. Interface Web

   * Portal acessado pelos administradores.
   * Disponibiliza comandos de sincronização, download do script de onboarding e painel de monitoramento.

2. Backend/API

   * Responsável por receber requisições da interface.
   * Controla autenticação, persistência de dados e execução das automações.

3. Camada de Orquestração

   * Executa Playbooks Ansible.
   * Gerencia conexões SSH e WinRM.
   * Provisiona softwares e configurações.

4. Agente de Onboarding

   * Script executado nos computadores do laboratório.
   * Realiza o primeiro cadastro da máquina.
   * Configura acesso remoto.
   * Agenda sincronizações automáticas.

5. Computadores Gerenciados

   * Máquinas Windows ou Linux pertencentes ao laboratório.
   * Permanecem sincronizadas com a configuração definida pelo sistema.

---

# Objetivos Funcionais

O sistema deverá permitir:

* Cadastro automático de computadores;
* Sincronização remota de máquinas;
* Instalação automatizada de softwares;
* Atualização de configurações;
* Monitoramento do estado dos computadores;
* Execução de sincronizações sob demanda;
* Sincronização automática periódica;
* Gerenciamento centralizado dos equipamentos.

---

# Objetivos Não Funcionais

O projeto deve priorizar:

* Segurança nas comunicações;
* Idempotência dos processos de instalação;
* Escalabilidade para múltiplos laboratórios;
* Alta disponibilidade do serviço;
* Facilidade de manutenção;
* Baixo acoplamento entre os componentes;
* Reprodutibilidade da infraestrutura.

---

# Tecnologias Principais

## Infraestrutura

* Proxmox VE
* KVM
* Linux Bridge
* Ubuntu/Debian

## Backend

* Python
* FastAPI
* Uvicorn

## Banco de Dados

* SQLite (MVP)

## Automação

* Ansible
* SSH
* WinRM
* PowerShell
* Bash

## Frontend

* HTML5
* Tailwind CSS
* JavaScript

## Versionamento

* Git
* GitHub

---

# MVP

A primeira versão deverá contemplar as seguintes funcionalidades:

* Login administrativo;
* Cadastro de computadores;
* Download do script de onboarding;
* Conexão inicial das máquinas;
* Execução manual de sincronização;
* Instalação automatizada de dependências;
* Painel de status das máquinas;
* Registro das sincronizações realizadas.

---

# Evoluções Futuras

Após a conclusão do MVP, o sistema poderá evoluir para incluir:

* Gerenciamento de softwares pela interface administrativa;
* Sincronização em lote;
* Dashboard avançado com métricas dos laboratórios;
* Inventário automático de hardware;
* Controle de versões das configurações;
* Notificações de falhas;
* Integração com LDAP ou Active Directory;
* Suporte a múltiplos laboratórios;
* Integração com ferramentas de observabilidade.

---

# Critérios de Sucesso

O projeto será considerado bem-sucedido quando:

* Um novo computador puder ser integrado ao ambiente executando apenas o script de onboarding;
* Todas as instalações forem reproduzíveis por meio dos Playbooks Ansible;
* As sincronizações puderem ser executadas remotamente através da interface web;
* O sistema fornecer uma visão centralizada do estado de todas as máquinas;
* O processo de manutenção do laboratório demandar significativamente menos intervenção manual em comparação ao processo tradicional.
