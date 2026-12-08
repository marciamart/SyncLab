# Guia passo a passo — Teste 2 (instalação nas máquinas virtuais)

Este guia leva você do zero até as tabelas e gráficos do Teste 2 (E2 do protocolo).
Siga na ordem. Cada etapa diz **como saber se deu certo** antes de seguir.

**Tempo total estimado:**
- preparação (etapas 1 a 9): **1 dia de trabalho** (boa parte é esperar instalar o Windows);
- teste completo (etapa 11): **10 horas ou mais**, rodando sozinho — deixe de um dia para o outro.

> **Sobre os comandos:** o que está nos blocos cinza você copia e cola.
> "PowerShell como Administrador" = menu Iniciar → digite *PowerShell* → botão direito → **Executar como administrador**.

---

## Antes de começar: o que você vai precisar

- [ ] Seu notebook ligado na tomada (ele vai ficar horas trabalhando).
- [ ] Internet funcionando (Wi-Fi ou cabo — tanto faz, as VMs usam a internet através do seu computador).
- [ ] Pelo menos **100 GB livres** no disco C: (hoje você tem cerca de 124 GB).
- [ ] A imagem do **Windows 11 Enterprise — avaliação de 90 dias** (arquivo .iso, ~5 GB):
      site da Microsoft **"Evaluation Center" → Windows 11 Enterprise → ISO 64 bits em português**.
      Salve em `C:\HyperV\Win11_Enterprise_Eval.iso` (crie a pasta `C:\HyperV`).

---

## Etapa 1 — Ligar o Hyper-V no seu computador

1. Confira se a virtualização está ligada: abra o **Gerenciador de Tarefas → Desempenho → CPU** e veja a linha **"Virtualização"**.
   - Se estiver **Habilitado**, siga.
   - Se estiver **Desabilitado**, é preciso ligar na BIOS do notebook (procure "Intel Virtualization Technology" / "VT-x"). Pesquise o modelo do seu notebook + "habilitar virtualização BIOS".
2. No **PowerShell como Administrador**:
   ```powershell
   Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V -All
   ```
3. Reinicie o computador quando ele pedir.

**Deu certo se:** no menu Iniciar aparece o **Gerenciador do Hyper-V**.

---

## Etapa 2 — Criar a "rede" das máquinas virtuais

As VMs ficam numa **rede interna** só delas, e o seu computador faz o papel de roteador (NAT): elas acessam a internet passando por ele e conversam com o SyncLab pelo IP fixo `192.168.100.1`. A placa Wi-Fi/Ethernet **não é mexida**, então sua internet não cai e o IP da sua casa pode mudar à vontade.

> Por que não ligar as VMs direto na rede da casa? Isso exige um "switch externo" no Wi-Fi, que costuma travar o Windows e deixar a internet ruim. A rede interna evita o problema.

1. **Se você já tentou o switch externo antes**, limpe a sobra (PowerShell como Administrador):
   ```powershell
   Get-VMSwitch | Where-Object SwitchType -eq External | Remove-VMSwitch -Force
   ```
   E apague a **Ponte de Rede**, se existir: `Win + R` → `ncpa.cpl` → botão direito em **Ponte de Rede** → **Excluir**. A internet volta ao normal em alguns segundos.
2. Crie a rede interna e o NAT (PowerShell como Administrador):
   ```powershell
   New-VMSwitch -Name "SyncLab-Interno" -SwitchType Internal
   New-NetIPAddress -IPAddress 192.168.100.1 -PrefixLength 24 -InterfaceAlias "vEthernet (SyncLab-Interno)"
   New-NetNat -Name "SyncLab-NAT" -InternalIPInterfaceAddressPrefix 192.168.100.0/24
   Set-NetConnectionProfile -InterfaceAlias "vEthernet (SyncLab-Interno)" -NetworkCategory Private
   ```
   Leva poucos segundos. (Se o último comando der erro, rode de novo daqui a 1 minuto — o Windows demora um pouco para "ver" a rede nova.)
3. Confira:
   ```powershell
   Get-VMSwitch; Get-NetNat
   ```

**Deu certo se:** aparece `SyncLab-Interno` (Internal) e `SyncLab-NAT`.

Valores que você vai usar no resto do guia (não precisa descobrir nada, são sempre estes):

| O quê | Valor |
|---|---|
| **IP do seu computador** (visto pelas VMs) | `192.168.100.1` |
| **Gateway** das VMs | `192.168.100.1` |
| LAB-PC01 | `192.168.100.201` |
| LAB-PC02 | `192.168.100.202` |
| LAB-PC03 | `192.168.100.203` |

---

## Etapa 3 — Diminuir a memória usada pelo Docker

Seu notebook tem 16 GB de RAM. Por padrão o Docker pode usar até 8 GB, o que não deixa espaço para 3 VMs.

1. Abra o Bloco de Notas e cole:
   ```
   [wsl2]
   memory=3GB
   ```
2. Salve como `C:\Users\Márcia Martins\.wslconfig` (atenção: o nome começa com ponto e **não** termina em .txt — em "Tipo", escolha "Todos os arquivos").
3. No PowerShell: `wsl --shutdown` e abra o Docker Desktop de novo.

---

## Etapa 4 — Criar a primeira máquina virtual (LAB-PC01)

1. No **PowerShell como Administrador**:
   ```powershell
   $vm = "LAB-PC01"
   New-VM -Name $vm -Generation 2 -MemoryStartupBytes 4GB -NewVHDPath "C:\HyperV\$vm.vhdx" -NewVHDSizeBytes 64GB -SwitchName "SyncLab-Interno"
   Set-VMProcessor $vm -Count 2
   Set-VMKeyProtector -VMName $vm -NewLocalKeyProtector
   Enable-VMTPM -VMName $vm
   Add-VMDvdDrive -VMName $vm -Path "C:\HyperV\Win11_Enterprise_Eval.iso"
   Set-VMFirmware $vm -FirstBootDevice (Get-VMDvdDrive -VMName $vm)
   Set-VM $vm -CheckpointType Production -AutomaticCheckpointsEnabled $false
   Start-VM $vm; vmconnect localhost $vm
   ```
2. Na janela que abrir, **aperte qualquer tecla logo** quando aparecer *"Press any key to boot from CD or DVD"*. Se perder o momento, feche, rode `Restart-VM LAB-PC01 -Force` e tente de novo.
3. Instale o Windows normalmente:
   - idioma português, "Não tenho chave" não aparece na versão de avaliação (segue direto);
   - a VM ainda **não tem internet** nesta hora (ela só ganha IP na Etapa 6). Se a instalação pedir rede, escolha **"Não tenho internet"**;
   - quando pedir conta Microsoft, escolha **"Opções de entrada" → "Ingressar em domínio"** para criar uma **conta local**. Use, por exemplo, usuário `aluno` e uma senha que você vai lembrar.
4. Já dentro do Windows da VM, deixe ela pronta para os testes:
   - **Pausar atualizações:** Configurações → Windows Update → **Pausar por 5 semanas**. (Uma atualização no meio do teste atrapalharia os tempos.)
   - **Nunca dormir:** abra o PowerShell **da VM** como Administrador e rode:
     ```powershell
     powercfg /change standby-timeout-ac 0
     powercfg /change monitor-timeout-ac 0
     ```

**Deu certo se:** o Windows da VM abre na área de trabalho. (A internet na VM só funciona depois da Etapa 6.)

---

## Etapa 5 — Criar LAB-PC02 e LAB-PC03 (cópias da primeira)

Em vez de instalar o Windows 3 vezes, copie a primeira VM.

1. **Desligue** a LAB-PC01 (menu Iniciar da VM → Desligar).
2. No **PowerShell como Administrador** do seu computador:
   ```powershell
   Export-VM -Name LAB-PC01 -Path C:\HyperV\export
   $vmcx = (Get-ChildItem "C:\HyperV\export\LAB-PC01\Virtual Machines\*.vmcx").FullName
   foreach ($nome in "LAB-PC02","LAB-PC03") {
     $nova = Import-VM -Path $vmcx -Copy -GenerateNewId -VirtualMachinePath "C:\HyperV\$nome" -VhdDestinationPath "C:\HyperV\$nome"
     Rename-VM -VM $nova -NewName $nome
   }
   Get-VM
   ```
   (Cada cópia ocupa uns 20–25 GB e leva alguns minutos.)
3. Para economizar memória, deixe cada VM usar memória "flexível" (com as VMs **desligadas**):
   ```powershell
   foreach ($nome in "LAB-PC01","LAB-PC02","LAB-PC03") {
     Set-VMMemory $nome -DynamicMemoryEnabled $true -MinimumBytes 2GB -StartupBytes 3GB -MaximumBytes 4GB
   }
   ```

**Deu certo se:** `Get-VM` lista as três VMs.

---

## Etapa 6 — Dar nome e IP fixo para cada VM

Faça isto **em cada uma** das três VMs (ligue, entre, abra o PowerShell **da VM** como Administrador).
Troque o IP e o nome conforme a VM (tabela da Etapa 2); o gateway é sempre `192.168.100.1`:

```powershell
# exemplo para a LAB-PC02
New-NetIPAddress -InterfaceAlias "Ethernet" -IPAddress 192.168.100.202 -PrefixLength 24 -DefaultGateway 192.168.100.1
Set-DnsClientServerAddress -InterfaceAlias "Ethernet" -ServerAddresses 8.8.8.8,1.1.1.1
Rename-Computer -NewName LAB-PC02 -Restart
```

> Se der erro dizendo que "Ethernet" não existe, rode `Get-NetAdapter` dentro da VM e use o nome que aparecer.

**Deu certo se:** depois de reiniciar, dentro da VM, `hostname` mostra o nome certo, `ipconfig` mostra o IP certo e o Edge abre um site.

---

## Etapa 7 — Primeiro "retrato" das VMs: `base-limpa`

Com as três VMs ligadas e configuradas, no **PowerShell como Administrador** do seu computador:

```powershell
foreach ($nome in "LAB-PC01","LAB-PC02","LAB-PC03") { Checkpoint-VM -Name $nome -SnapshotName "base-limpa" }
```

Isso guarda o estado "Windows recém-instalado, sem SyncLab". (Não é usado no Teste 2, mas o protocolo pede e serve se você quiser fazer a instalação manual depois.)

---

## Etapa 8 — Ligar o SyncLab em "modo avaliação"

1. Abra o arquivo `.env` na raiz do projeto e ajuste estas linhas:
   ```
   SYNCLAB_EVAL_MODE=true
   SYNCLAB_PUBLIC_URL=http://192.168.100.1:8080
   ```
   Confira também que `OPENAI_API_KEY` tem a sua chave de verdade.
2. Abra o **Docker Desktop** e espere ele ficar verde ("Engine running").
3. No terminal do VS Code, na pasta do projeto:
   ```powershell
   docker compose up -d --build
   ```
   A primeira vez demora alguns minutos.
4. Se o Windows perguntar sobre o **Firewall** para o Docker, clique em **Permitir** (redes privadas).

**Deu certo se:**
- no seu computador, `http://localhost:8080` abre o painel do SyncLab;
- **dentro de uma VM**, o Edge abre `http://192.168.100.1:8080`. Se não abrir, veja "Problemas comuns" no fim.

---

## Etapa 9 — Cadastrar as VMs no SyncLab e tirar o retrato `pos-onboarding`

Faça em **cada VM**:

1. Dentro da VM, abra o Edge em `http://192.168.100.1:8080`, entre com a sua conta. Na primeira vez, clique em **Cadastrar** e crie a conta com o SIAPE `1000001` e a **mesma senha** de `SYNCLAB_DEFAULT_ADMIN_PASSWORD` no `.env` (os scripts do teste entram com esses dados).
2. Vá em **Onboarding** e baixe o **SyncLab-Setup.ps1**.
3. Abra o PowerShell **da VM** como Administrador e rode:
   ```powershell
   PowerShell -ExecutionPolicy Bypass -File "$env:USERPROFILE\Downloads\SyncLab-Setup.ps1"
   ```
4. Espere terminar. No painel, a máquina deve aparecer **online / pronta**.

Quando as **três** estiverem online no painel, **sem nenhuma sincronização feita ainda**, tire o segundo retrato (PowerShell como Administrador do seu computador):

```powershell
foreach ($nome in "LAB-PC01","LAB-PC02","LAB-PC03") { Checkpoint-VM -Name $nome -SnapshotName "pos-onboarding" }
Get-VMCheckpoint -VMName LAB-PC01,LAB-PC02,LAB-PC03 | Select-Object VMName, Name
```

**Deu certo se:** a lista mostra `base-limpa` e `pos-onboarding` para as três VMs.

> **Não apague** os volumes do Docker depois disso (não use `docker compose down -v`). O retrato guarda a "chave" do servidor; se o servidor gerar outra, as VMs param de aceitar a conexão e você terá que refazer esta etapa.

---

## Etapa 10 — Configurar o teste

### 10.1 Dados das VMs
Abra `evaluation/config/eval_config.json` e preencha os IPs que você usou:

```json
"vms": [
  {"name": "LAB-PC01", "hostname": "LAB-PC01", "ip": "192.168.100.201", "machine_uuid": ""},
  {"name": "LAB-PC02", "hostname": "LAB-PC02", "ip": "192.168.100.202", "machine_uuid": ""},
  {"name": "LAB-PC03", "hostname": "LAB-PC03", "ip": "192.168.100.203", "machine_uuid": ""}
],
```

### 10.2 Velocidade da internet
Abra **speedtest.net** no seu computador, rode o teste e anote no mesmo arquivo:

```json
"velocidade_internet_download_mbps": 300,
"velocidade_internet_upload_mbps": 150,
```

(Faça isso de novo no dia em que rodar o teste completo.)

### 10.3 Lista de programas
Confira `evaluation/config/tools_sync.json`. São os 10 programas que o SyncLab vai instalar. Se quiser trocar algum, troque **agora** — depois de começar, não mude mais.

### 10.4 Programas no painel
No terminal, na pasta `evaluation\scripts`:

```powershell
cd evaluation\scripts
py -3 prepare_playbook.py --apply
```

Ele cadastra no SyncLab exatamente esses 10 programas e desliga qualquer outro.

**Deu certo se:** termina com `playbook congelado: fingerprint=...`.
Depois, abra **Configurações** no painel e confira se cada programa tem o nome certo. Se algum foi resolvido errado (ex.: um programa diferente), corrija ali e rode o comando de novo.

---

## Etapa 11 — Conferir se está tudo pronto

Com as três VMs ligadas:

```powershell
py -3 check_env.py
```

Ele testa, para cada VM: se o servidor alcança a VM, se ela está online no painel e se ela tem internet.

**Deu certo se:** todas as linhas começam com `OK`. Se alguma der `FALHA`, veja "Problemas comuns".

---

## Etapa 12 — Ensaio rápido (recomendado)

Antes das 10 horas, faça um teste curto com 1 máquina, sem restaurar retratos:

```powershell
py -3 e2_sync.py --cenarios 1 --reps 1 --sem-restaurar
```

Leva de 20 a 60 minutos (instala os 10 programas na LAB-PC01 e depois roda de novo).
Os resultados vão para arquivos separados (`*_ensaio.csv`) e **não contam** para o TCC.

Para ver o resultado do ensaio:
```powershell
py -3 analyze.py --ensaio
```
Abra `evaluation/results/summary/ensaio/resumo.md`.

**Deu certo se:** o resumo mostra tempo, taxa de sucesso e a linha de idempotência. Se algum programa falhou, veja o motivo em `results/summary/ensaio/e2_falhas.csv` antes de seguir.

---

## Etapa 13 — Teste completo

1. **Prepare o computador:**
   - na tomada, com **suspensão desligada** (Configurações → Sistema → Energia → "Nunca");
   - feche programas pesados (navegador com muitas abas, jogos etc.);
   - não use a internet para downloads grandes durante o teste.
2. Abra o **PowerShell como Administrador** (precisa ser administrador para ele controlar as VMs), e:
   ```powershell
   cd "C:\Users\Márcia Martins\OneDrive\Desktop\UFC\TCC\projeto\evaluation\scripts"
   py -3 e2_sync.py
   ```
3. Ele faz sozinho, para 1, 2 e 3 máquinas, 5 vezes cada:
   volta as VMs ao retrato `pos-onboarding` → liga → espera ficarem online → instala os 10 programas → instala de novo (para ver se ele percebe que já está instalado).
4. **Deixe rodando.** Você pode acompanhar as mensagens na tela.

**Se parar no meio** (queda de energia, erro, você fechou a janela): só rode `py -3 e2_sync.py` de novo. Ele **continua de onde parou** e anota o problema em `results/notas_validade.md`.

**Se a máquina não aguentar 3 VMs** (fica muito lenta ou as VMs não ligam): o protocolo permite usar "o máximo que o host suportar". Em `eval_config.json`, troque `"cenarios_n_vms": [1, 2, 3]` por `[1, 2]`, anote o motivo em `results/notas_validade.md` e rode de novo.

---

## Etapa 14 — Gerar os resultados para o TCC

```powershell
py -3 analyze.py
```

Tudo fica em `evaluation/results/summary/`:

| Arquivo | O que é |
|---|---|
| `resumo.md` | resumo dos números, em texto |
| `e2_tempo.tex` | tabela: tempo de instalação por número de máquinas |
| `e2_sucesso_ferramenta.tex` | tabela: quais programas instalaram certo |
| `e2_sucesso_maquina.tex` | tabela: sucesso por máquina |
| `e2_idempotencia.tex` | tabela: o que aconteceu na segunda instalação |
| `e2_escalabilidade.pdf` | gráfico: tempo × número de máquinas |
| `e2_tempo_por_ferramenta.pdf` | gráfico: quanto cada programa demorou |
| `e2_falhas.csv` | lista das instalações que falharam e o motivo |

No LaTeX, inclua as tabelas com `\input{e2_tempo.tex}` (precisa de `\usepackage{booktabs}`) e os gráficos com `\includegraphics{e2_escalabilidade.pdf}`.

Quando tiver os resultados, me chame que eu te ajudo a entendê-los, como fizemos no Teste 1.

---

## Problemas comuns

**A VM não abre `http://192.168.100.1:8080`**
- Dentro da VM: `ping 192.168.100.1`. Se não responder, revise o IP da Etapa 6 e confira no seu computador se `Get-NetIPAddress -InterfaceAlias "vEthernet (SyncLab-Interno)"` mostra `192.168.100.1` (às vezes some depois de reiniciar; rode de novo o `New-NetIPAddress` da Etapa 2).
- No seu computador: Configurações → Privacidade e segurança → Segurança do Windows → Firewall → "Permitir um aplicativo" → marque **Docker Desktop Backend** em redes privadas.
- Confira se a rede interna está como **Privada**: `Get-NetConnectionProfile`. Se `vEthernet (SyncLab-Interno)` estiver como Public, rode o `Set-NetConnectionProfile` da Etapa 2.

**`check_env` diz FALHA na "porta 22"**
- A VM está ligada? O IP no `eval_config.json` está certo?
- Dentro da VM, no PowerShell: `Get-Service sshd` deve mostrar **Running**. Se não, rode o SyncLab-Setup.ps1 de novo.

**`check_env` diz que a VM não está online**
- Espere 2 minutos (o "sinal de vida" da VM é enviado a cada 2 minutos).
- Confira dentro da VM se o Edge abre `http://192.168.100.1:8080`.

**`check_env` diz FALHA em "internet na VM"**
- Dentro da VM, abra um site. Se não abrir, revise o gateway (`192.168.100.1`) e o DNS da Etapa 6.
- No seu computador, confira se o NAT existe: `Get-NetNat`. Se não aparecer `SyncLab-NAT`, rode de novo o `New-NetNat` da Etapa 2.

**Erro dizendo que o Hyper-V não respondeu / "Get-VM"**
- Você abriu o PowerShell **como Administrador**? Os comandos que mexem nas VMs exigem isso.

**O teste diz que "o playbook mudou durante a bateria"**
- Alguém alterou os programas no painel no meio do teste. Rode `py -3 prepare_playbook.py --apply` e depois `py -3 e2_sync.py` de novo.

**Uma VM demora muito para ficar online depois de restaurar**
- O teste espera até 15 minutos. Se passar disso, ele para e anota. Abra a VM pelo Gerenciador do Hyper-V para ver se ela travou em alguma tela (ex.: atualização do Windows). Depois rode de novo.

**Acabou o espaço em disco**
- Apague `C:\HyperV\export` (a cópia usada na Etapa 5) e a ISO, se já não precisar.

---

## Resumo rápido (para quando já estiver tudo preparado)

```powershell
cd "C:\Users\Márcia Martins\OneDrive\Desktop\UFC\TCC\projeto"
docker compose up -d
cd evaluation\scripts
py -3 check_env.py            # tudo OK?
py -3 e2_sync.py              # PowerShell como Administrador; ~10 h
py -3 analyze.py              # tabelas e gráficos em results\summary
```
