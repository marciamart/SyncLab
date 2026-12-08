# SyncLab Setup - Unifica Bootstrap + Heartbeat + envio de sessão de onboarding
# Execucao: PowerShell -ExecutionPolicy Bypass -File .\SyncLab-Setup.ps1
# Requer: privilegios de Administrador

[CmdletBinding()]
param(
    [string]$ApiBaseUrl = '${{SYNCLAB_API_BASE_URL}}',
    [string]$OnboardingSessionId = '${{SYNCLAB_ONBOARDING_SESSION_ID}}',
    [string]$OnboardingSessionToken = '${{SYNCLAB_ONBOARDING_SESSION_TOKEN}}',
    # Conteudo do SyncLab-Agent.ps1 em base64, injetado pela API no download.
    # Base64 (e nao texto puro) porque o agente contem aspas, '@' e crases que
    # quebrariam qualquer here-string.
    [string]$AgentScriptB64 = '${{SYNCLAB_AGENT_B64}}',
    [string]$SyncLabDir = 'C:\ProgramData\SyncLab',
    [string]$SshProgramData = 'C:\ProgramData\ssh',
    [ValidateRange(1, 60)]
    [int]$HeartbeatIntervalMinutes = 2,
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

# -----------------------------------------------------------------------------
# Logging em arquivo + console
# -----------------------------------------------------------------------------

$SetupScriptLogPath = $null
function Initialize-SetupLogging {
    param([string]$BaseDir)
    $logsDir = Join-Path $BaseDir 'logs'
    if (-not (Test-Path -LiteralPath $logsDir)) {
        try {
            New-Item -ItemType Directory -Path $logsDir -Force -ErrorAction Stop | Out-Null
        } catch {
            return
        }
    }
    $fname = "setup_$(Get-Date -Format 'yyyyMMdd').log"
    $script:SetupScriptLogPath = Join-Path $logsDir $fname
    try {
        if (-not (Test-Path -LiteralPath $script:SetupScriptLogPath)) {
            New-Item -ItemType File -Path $script:SetupScriptLogPath -Force -ErrorAction Stop | Out-Null
        }
    } catch {
        $script:SetupScriptLogPath = $null
    }
}

function Write-LogLine {
    param([string]$Line)
    if (-not $script:SetupScriptLogPath) { return }
    try {
        Add-Content -LiteralPath $script:SetupScriptLogPath -Value $Line -Encoding UTF8 -ErrorAction SilentlyContinue
    } catch {}
}

# -----------------------------------------------------------------------------
# Utilitarios
# -----------------------------------------------------------------------------

function Write-Step {
    param([string]$Message, [string]$Level = 'INFO')
    $ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    switch ($Level) {
        'OK'    { Write-Host "[$ts] [ OK  ] $Message" -ForegroundColor Green }
        'WARN'  { Write-Host "[$ts] [WARN ] $Message" -ForegroundColor Yellow }
        'ERR'   { Write-Host "[$ts] [ ERR ] $Message" -ForegroundColor Red }
        default { Write-Host "[$ts] [INFO ] $Message" -ForegroundColor Cyan }
    }
    try {
        Write-LogLine -Line "[$ts] [$Level] $Message"
    } catch {}
}

function Test-AdminSid {
    $adm = [Security.Principal.WellKnownSidType]::BuiltinAdministratorsSid
    try {
        $sid = New-Object Security.Principal.SecurityIdentifier($adm, $null)
        $account = $sid.Translate([Security.Principal.NTAccount])
        return [string]$account.Value
    } catch {
        return 'Administrators'
    }
}

function Set-ProtectedAcl {
    param([string]$LiteralPath)
    $adminName = Test-AdminSid
    try {
        icacls.exe $LiteralPath /inheritance:r /grant "${adminName}:F" /grant "SYSTEM:F" | Out-Null
    } catch {
        Write-Step "Permissoes ajuste falhou (icacls): $_" -Level WARN
    }
}

function Resolve-ApiBaseUrl {
    if ($ApiBaseUrl -and $ApiBaseUrl -notlike '*{{SYNCLAB_*') {
        return $ApiBaseUrl.TrimEnd('/')
    }
    $envVar = $env:SYNCLAB_API_BASE_URL
    if ($envVar) { return $envVar.TrimEnd('/') }
    return 'http://127.0.0.1:8000'
}

function Test-IsAdmin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($id)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function New-DirectoryIfMissing {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) {
        New-Item -ItemType Directory -Path $Path -Force | Out-Null
    }
}

function ConvertTo-IsoUtc {
    param([datetime]$Value)
    return $Value.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ss.fffZ')
}

function Resolve-OnboardingSessionId {
    if ($OnboardingSessionId -and $OnboardingSessionId -notlike '*{{SYNCLAB_*') {
        return $OnboardingSessionId
    }
    return $null
}

function Resolve-OnboardingSessionToken {
    if ($OnboardingSessionToken -and $OnboardingSessionToken -notlike '*{{SYNCLAB_*') {
        return $OnboardingSessionToken
    }
    return $null
}

# -----------------------------------------------------------------------------
# Coleta de dados da maquina
# -----------------------------------------------------------------------------

function Get-MachineHostname {
    return [System.Net.Dns]::GetHostEntry([string]$env:COMPUTERNAME).HostName
}

function Get-MachineIpAddress {
    $ifaces = Get-CimInstance -ClassName Win32_NetworkAdapterConfiguration -ErrorAction Stop |
        Where-Object { $_.IPEnabled -eq $true }
    foreach ($iface in $ifaces) {
        foreach ($ip in ($iface.IPAddress -as [string[]])) {
            if (-not $ip) { continue }
            if ($ip -eq '127.0.0.1' -or $ip -eq '::1') { continue }
            if ($ip -match '^169\.254\.') { continue }
            if ($ip -match ':') { continue }
            return $ip
        }
    }
    throw 'Nao foi possivel identificar um endereco IP valido da maquina.'
}

function Get-MachineMacAddress {
    $iface = Get-CimInstance -ClassName Win32_NetworkAdapterConfiguration -ErrorAction Stop |
        Where-Object { $_.IPEnabled -eq $true } |
        Select-Object -First 1
    if (-not $iface -or -not $iface.MACAddress) {
        throw 'Nao foi possivel identificar o endereco MAC da maquina.'
    }
    return $iface.MACAddress
}

function Get-MachineOsInfo {
    $os = Get-CimInstance -ClassName Win32_OperatingSystem -ErrorAction Stop
    $caption = [string]$os.Caption
    $version = [string]$os.Version
    if (-not $version) {
        $version = [string]$os.BuildNumber
    }
    return @($caption, $version)
}

# -----------------------------------------------------------------------------
# Configuracao OpenSSH
# -----------------------------------------------------------------------------

function Test-OpenSshServerInstalled {
    $cap = Get-WindowsCapability -Online -ErrorAction Stop |
        Where-Object { $_.Name -like 'OpenSSH.Server~~~~0.0.1.0' } |
        Select-Object -First 1
    if ($cap -and $cap.State -eq 'Installed') { return $true }
    try {
        $svc = Get-Service -Name sshd -ErrorAction Stop
        return [bool]$svc
    } catch {
        return $false
    }
}

function Install-OpenSshServer {
    Write-Step 'Instalando OpenSSH Server...'
    $cap = Get-WindowsCapability -Online -ErrorAction Stop |
        Where-Object { $_.Name -like 'OpenSSH.Server~~~~0.0.1.0' } |
        Select-Object -First 1
    if ($cap) {
        Add-WindowsCapability -Online -Name $cap.Name -ErrorAction Stop | Out-Null
    } else {
        try {
            Install-WindowsFeature -Name OpenSSH-Server -ErrorAction Stop | Out-Null
        } catch {
            Write-Step 'OpenSSH Server nao foi instalado via Capability/Feature. Tentando continuar...' -Level WARN
        }
    }
}

function Set-SshdAutomatic {
    Write-Step 'Configurando servico sshd para inicializacao automatica...'
    try {
        Set-Service -Name sshd -StartupType Automatic -ErrorAction Stop
    } catch {
        try {
            sc.exe config sshd start= auto | Out-Null
        } catch {
            Write-Step 'Falha ao configurar StartupType do sshd automaticamente.' -Level WARN
        }
    }
    try {
        $svc = Get-Service -Name sshd -ErrorAction Stop
        if ($svc.Status -ne 'Running') {
            Start-Service -Name sshd -ErrorAction Stop
        }
    } catch {
        Write-Step 'Falha ao iniciar servico sshd. Verifique manualmente.' -Level WARN
    }
}

function Set-SshdDefaultShell {
    Write-Step 'Configurando shell padrao do SSHD para PowerShell.exe...'
    $regPath = 'HKLM:\SOFTWARE\OpenSSH'
    if (-not (Test-Path -LiteralPath $regPath)) {
        New-Item -Path $regPath -Force -ErrorAction Stop | Out-Null
    }
    $pwshExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    try {
        Set-ItemProperty -LiteralPath $regPath -Name 'DefaultShell' -Value $pwshExe -Force -ErrorAction Stop

        # NAO definir DefaultShellCommandOption/DefaultShellEscapeArguments: no
        # OpenSSH 9.5 (Windows 11) o sshd ja chama o PowerShell com "-c" e o valor
        # extra vira TEXTO do comando ("-NoProfile : O termo nao e reconhecido"),
        # quebrando todos os modulos Ansible. Remove sobras de setups antigos.
        foreach ($name in 'DefaultShellCommandOption', 'DefaultShellEscapeArguments') {
            Remove-ItemProperty -LiteralPath $regPath -Name $name -ErrorAction SilentlyContinue
        }

        Write-Step "DefaultShell do SSHD definido como: $pwshExe" -Level OK
    } catch {
        Write-Step "Falha ao definir DefaultShell do SSHD (reg add): $_" -Level WARN
        return
    }

    # A mudanca so passa a valer depois do restart do servico.
    try {
        Restart-Service -Name sshd -Force -ErrorAction Stop
        Write-Step 'Servico sshd reiniciado para aplicar o shell padrao.' -Level OK
    } catch {
        Write-Step "Nao foi possivel reiniciar o sshd: $_" -Level WARN
    }
}

function Get-BuiltinAdministratorAccount {
    # O nome muda com o idioma do Windows ('Administrator' / 'Administrador'), mas
    # o SID da conta interna sempre termina em -500. Buscar pelo SID e o unico
    # jeito que funciona em qualquer locale.
    try {
        return (Get-LocalUser -ErrorAction Stop | Where-Object { $_.SID.Value -like '*-500' } | Select-Object -First 1)
    } catch {
        return $null
    }
}

function Enable-BuiltinAdministratorAccount {
    param([string]$FallbackPassword)
    Write-Step 'Validando conta BUILTIN Administrador (SID *-500)...'

    $adm = Get-BuiltinAdministratorAccount
    if (-not $adm) {
        Write-Step 'Nao foi possivel localizar conta BUILTIN Administrador. Pulei etapa.' -Level WARN
        return
    }
    if ($adm.Enabled -eq $false) {
        try {
            Enable-LocalUser -SID $adm.SID -ErrorAction Stop
            Write-Step "Conta Administrador ($($adm.Name)) habilitada." -Level OK
        } catch {
            Write-Step "Falha ao habilitar Administrador: $_" -Level WARN
        }
    }
    try {
        Set-LocalUser -SID $adm.SID -PasswordNeverExpires:$true -ErrorAction Stop
    } catch { }
    if ($FallbackPassword) {
        try {
            $sec = ConvertTo-SecureString $FallbackPassword -AsPlainText -Force
            Set-LocalUser -SID $adm.SID -Password $sec -ErrorAction Stop
            Write-Step 'Senha da conta Administrador aplicada (PasswordNeverExpires=True).' -Level OK
        } catch {
            Write-Step "Falha ao definir senha do Administrador: $_" -Level WARN
        }
    }
    try {
        # S-1-5-32-544 = grupo Administradores local, independente de idioma.
        $group = Get-LocalGroup -SID 'S-1-5-32-544' -ErrorAction Stop
        Add-LocalGroupMember -SID $group.SID -Member $adm.SID -ErrorAction SilentlyContinue
    } catch { }
}

function New-FirewallRuleSsh {
    Write-Step 'Liberando porta SSH (22) no Firewall do Windows...'
    $ruleName = 'SyncLab SSH (Port 22)'
    $existing = Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue
    if (-not $existing) {
        New-NetFirewallRule -DisplayName $ruleName `
            -Direction Inbound -Protocol TCP -LocalPort 22 -Action Allow `
            -ErrorAction Stop | Out-Null
    }
}

function Get-ServerPublicKeyText {
    param([string]$BaseUrl)
    $uri = "$BaseUrl/api/v1/bootstrap/public-key?format=text"
    Write-Step "Baixando chave publica do servidor: $uri"
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri $uri -TimeoutSec 30 -ErrorAction Stop
        $key = [string]$response.Content
        $key = $key.Trim()
        if (-not $key) { throw 'A resposta da API nao retornou uma chave publica.' }
        return $key
    } catch {
        throw "Falha ao baixar chave publica do servidor: $_"
    }
}

function Add-PublicKeyToAuthorizedKeys {
    param([string]$PublicKeyText)
    New-DirectoryIfMissing -Path $SshProgramData
    $adminKeys = Join-Path $SshProgramData 'administrators_authorized_keys'
    $existing = ''
    if (Test-Path -LiteralPath $adminKeys) {
        $existing = Get-Content -LiteralPath $adminKeys -Raw -Encoding UTF8 -ErrorAction SilentlyContinue
    }
    if ($existing -match [regex]::Escape($PublicKeyText)) {
        Write-Step 'Chave publica ja presente em administrators_authorized_keys.' -Level OK
        return
    }
    $content = if ($existing -and -not $existing.EndsWith("`n")) { "$existing`n$PublicKeyText`n" } else { "$existing$PublicKeyText`n" }
    Set-Content -LiteralPath $adminKeys -Value $content -Encoding UTF8 -ErrorAction Stop
    Write-Step 'Ajustando permissões de administrators_authorized_keys...'
    Set-ProtectedAcl -LiteralPath $adminKeys
}

# -----------------------------------------------------------------------------
# Registro na API e persistencia
# -----------------------------------------------------------------------------

function Invoke-MachineRegister {
    param(
        [string]$BaseUrl,
        [hashtable]$Payload
    )
    $uri = "$BaseUrl/api/v1/machines/register"
    Write-Step "Registrando maquina na API: $uri"
    $body = $Payload | ConvertTo-Json -Depth 10
    try {
        $response = Invoke-RestMethod -UseBasicParsing -Method Post -Uri $uri `
            -ContentType 'application/json' -Body $body -TimeoutSec 30 -ErrorAction Stop
        if (-not $response -or -not $response.machine_uuid) {
            throw 'A resposta da API nao continha machine_uuid.'
        }
        return [string]$response.machine_uuid
    } catch {
        throw "Falha ao registrar maquina na API: $_"
    }
}

function Write-MachineJson {
    param(
        [string]$MachineUuid,
        [hashtable]$Payload,
        [string]$BaseUrl,
        [string]$SessionId,
        [string]$SessionToken
    )
    New-DirectoryIfMissing -Path $SyncLabDir
    $path = Join-Path $SyncLabDir 'machine.json'
    $out = [ordered]@{
        machine_uuid            = $MachineUuid
        hostname                = [string]$Payload.hostname
        ip                      = [string]$Payload.ip
        mac_address             = [string]$Payload.mac
        operating_system        = [string]$Payload.os
        os_version              = [string]$Payload.version
        api_base_url            = $BaseUrl
        registered_at           = ConvertTo-IsoUtc (Get-Date)
        onboarding_session_id   = if ($SessionId) { $SessionId } else { $null }
    }
    $out | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $path -Encoding UTF8 -ErrorAction Stop
    try {
        Set-ProtectedAcl -LiteralPath $SyncLabDir
        Set-ProtectedAcl -LiteralPath $path
    } catch {
        Write-Step 'Permissoes do SyncLabDir nao ajustadas.' -Level WARN
    }
    return $path
}

function Invoke-CompleteOnboardingSession {
    param(
        [string]$BaseUrl,
        [string]$SessionId,
        [string]$SessionToken,
        [string]$MachineUuid,
        [int]$MaxRetries = 3,
        [int]$BaseDelaySeconds = 2
    )
    $uri = "$BaseUrl/api/v1/bootstrap/onboarding-sessions/$SessionId/complete"
    $body = @{
        session_token = $SessionToken
        machine_uuid  = $MachineUuid
    } | ConvertTo-Json -Depth 10
    for ($attempt = 1; $attempt -le $MaxRetries; $attempt++) {
        try {
            Write-Step "Notificando conclusao da sessao de onboarding (tentativa $attempt/$MaxRetries)..."
            $response = Invoke-RestMethod -UseBasicParsing -Method Post -Uri $uri `
                -ContentType 'application/json' -Body $body -TimeoutSec 30 -ErrorAction Stop
            Write-Step "Sessao de onboarding concluida na API. SessionId=$SessionId" -Level OK
            return $response
        } catch {
            $msg = "Falha ao concluir sessao de onboarding (tentativa $attempt): $($_.Exception.Message)"
            if ($attempt -eq $MaxRetries) {
                Write-Step $msg -Level WARN
                Write-Step 'O processo de registro na nuvem foi concluido; a notificacao de sessao nao compromete o funcionamento do heartbeat.' -Level WARN
                return $null
            }
            Write-Step $msg -Level WARN
            $delay = [int]([math]::Pow($BaseDelaySeconds, $attempt))
            Write-Step "Aguardando ${delay}s antes de nova tentativa..." -Level WARN
            Start-Sleep -Seconds $delay
        }
    }
}

# -----------------------------------------------------------------------------
# Agente SyncLab + Tarefas Agendadas
#
# O agente NAO e mais embutido aqui como here-string: ele vive em
# bootstrap-scripts/SyncLab-Agent.ps1, fonte unica de verdade, e chega ate aqui
# em base64 injetado pela API (ou e lido do arquivo vizinho quando o setup roda
# direto do repositorio). O proprio agente registra as duas tarefas agendadas,
# entao a definicao do XML tambem tem um dono so.
# -----------------------------------------------------------------------------

function Resolve-AgentScriptContent {
    if ($AgentScriptB64 -and $AgentScriptB64 -notlike '*{{SYNCLAB_*') {
        try {
            $bytes = [Convert]::FromBase64String($AgentScriptB64)
            return [System.Text.Encoding]::UTF8.GetString($bytes)
        } catch {
            throw "O conteudo do agente veio corrompido da API (base64 invalido): $_"
        }
    }

    # Execucao direta do repositorio: usa o arquivo vizinho.
    $neighbour = Join-Path $PSScriptRoot 'SyncLab-Agent.ps1'
    if (Test-Path -LiteralPath $neighbour) {
        Write-Step "Agente lido do arquivo local: $neighbour"
        return (Get-Content -LiteralPath $neighbour -Raw -Encoding UTF8 -ErrorAction Stop)
    }

    throw "Nao foi possivel obter o SyncLab-Agent.ps1 (nem via API, nem em $neighbour)."
}

function Install-SyncLabAgent {
    param([string]$DestinationPath)

    $content = Resolve-AgentScriptContent

    # Falha cedo e com mensagem clara se o agente nao compilar nesta maquina --
    # foi assim que um '??' de PowerShell 7 passou despercebido no script antigo.
    $parseErrors = $null
    [System.Management.Automation.Language.Parser]::ParseInput(
        $content, [ref]$null, [ref]$parseErrors) | Out-Null
    if ($parseErrors -and $parseErrors.Count -gt 0) {
        throw "O SyncLab-Agent.ps1 tem erro de sintaxe: $($parseErrors[0].Message)"
    }

    Set-Content -LiteralPath $DestinationPath -Value $content -Encoding UTF8 -ErrorAction Stop
    try {
        Set-ProtectedAcl -LiteralPath $DestinationPath
    } catch {}
    Write-Step "Agente instalado em $DestinationPath" -Level OK
}

function Install-SyncLabTasksViaAgent {
    param([string]$AgentPath)

    Write-Step 'Registrando tarefas agendadas (SyncLab.Heartbeat + SyncLab.Watchdog)...'
    $output = & powershell.exe -ExecutionPolicy Bypass -NoProfile -NonInteractive `
        -File $AgentPath -Mode Install -IntervalMinutes $HeartbeatIntervalMinutes 2>&1
    $exitCode = $LASTEXITCODE

    foreach ($line in ($output -as [string[]])) {
        if ([string]::IsNullOrWhiteSpace([string]$line)) { continue }
        Write-LogLine -Line "agent.stdout $line"
    }
    if ($exitCode -ne 0) {
        throw "O agente falhou ao instalar as tarefas agendadas (exit=$exitCode). Veja o log da sessao."
    }
}

function Test-HeartbeatTaskHealthy {
    # O bug antigo registrava a tarefa "com sucesso" e sem repeticao nenhuma.
    # Aqui conferimos o resultado real em vez de confiar no registro.
    $expected = "PT${HeartbeatIntervalMinutes}M"
    try {
        $task = Get-ScheduledTask -TaskName 'SyncLab.Heartbeat' -ErrorAction Stop
    } catch {
        Write-Step "Tarefa SyncLab.Heartbeat nao foi encontrada apos a instalacao." -Level ERR
        return $false
    }

    $repeating = @($task.Triggers | Where-Object { $_.Repetition -and $_.Repetition.Interval -eq $expected })
    if ($repeating.Count -eq 0) {
        Write-Step "Tarefa SyncLab.Heartbeat existe mas SEM repeticao de $expected." -Level ERR
        return $false
    }
    foreach ($trigger in $repeating) {
        if ($trigger.Repetition.Duration) {
            Write-Step "A repeticao tem Duration='$($trigger.Repetition.Duration)' e vai expirar. Deveria ser infinita." -Level ERR
            return $false
        }
    }

    $watchdog = Get-ScheduledTask -TaskName 'SyncLab.Watchdog' -ErrorAction SilentlyContinue
    if (-not $watchdog) {
        Write-Step 'Tarefa SyncLab.Watchdog nao foi criada; o auto-reparo ficaria sem rede de seguranca.' -Level WARN
    }

    Write-Step "Heartbeat a cada $expected com repeticao infinita, $($task.Triggers.Count) gatilhos, conta $($task.Principal.UserId)." -Level OK
    return $true
}

# -----------------------------------------------------------------------------
# Main
# -----------------------------------------------------------------------------

try {
    New-DirectoryIfMissing -Path $SyncLabDir
    Initialize-SetupLogging -BaseDir $SyncLabDir
    if ($script:SetupScriptLogPath) {
        Write-Host "Log do setup sendo gravado em: $($script:SetupScriptLogPath)"
    }

    Write-Step '=== SyncLab Setup iniciado (Bootstrap + Heartbeat unificados) ==='

    $resolvedApiUrl = Resolve-ApiBaseUrl
    Write-Step "API SyncLab alvo: $resolvedApiUrl"

    $resolvedSessionId = Resolve-OnboardingSessionId
    $resolvedSessionToken = Resolve-OnboardingSessionToken
    if ($resolvedSessionId) {
        Write-Step "Sessao de onboarding ativa: $resolvedSessionId"
    } else {
        Write-Step 'Nenhuma sessao de onboarding ativa detectada (modo legacy).' -Level WARN
    }

    if (-not (Test-IsAdmin)) {
        Write-Step 'Este script deve ser executado como Administrador.' -Level ERR
        exit 1
    }
    Write-Step 'Execucao privilegiada confirmada.' -Level OK

    $machineJsonPath = Join-Path $SyncLabDir 'machine.json'
    $existingMachineUuid = $null
    if ((Test-Path -LiteralPath $machineJsonPath) -and -not $Force) {
        $existing = Get-Content -LiteralPath $machineJsonPath -Raw -Encoding UTF8 | ConvertFrom-Json -ErrorAction SilentlyContinue
        if ($existing -and $existing.machine_uuid) {
            $existingMachineUuid = [string]$existing.machine_uuid
            Write-Step "Machine UUID existente encontrado em $machineJsonPath. Entrando em modo reparo/idempotente para validar e recriar etapas ausentes." -Level WARN
        }
    }

    New-DirectoryIfMissing -Path $SyncLabDir
    New-DirectoryIfMissing -Path (Join-Path $SyncLabDir 'logs')

    # 1) OpenSSH
    if (-not (Test-OpenSshServerInstalled)) {
        Install-OpenSshServer
    }
    Write-Step 'OpenSSH Server disponivel.' -Level OK
    Enable-BuiltinAdministratorAccount -FallbackPassword 'S3nh4!SyncLab_Forte2026!TCC'
    Set-SshdAutomatic
    Set-SshdDefaultShell
    New-FirewallRuleSsh

    # 2) Chave publica e SSH authorized_keys
    $publicKey = Get-ServerPublicKeyText -BaseUrl $resolvedApiUrl
    Add-PublicKeyToAuthorizedKeys -PublicKeyText $publicKey
    Write-Step 'Chave publica do servidor instalada.' -Level OK

    # 3) Coleta
    $hostname = Get-MachineHostname
    $ip = Get-MachineIpAddress
    $mac = Get-MachineMacAddress
    $osInfo = Get-MachineOsInfo
    $osName, $osVersion = $osInfo[0], $osInfo[1]
    Write-Step "Hostname=$hostname IP=$ip MAC=$mac OS=$osName Version=$osVersion" -Level OK

    # 4) Registro na API / reaproveitamento
    $registerPayload = @{
        hostname = $hostname
        ip       = $ip
        mac      = $mac
        os       = $osName
        version  = $osVersion
    }
    if ($existingMachineUuid -and -not $Force) {
        $machineUuid = $existingMachineUuid
        Write-Step "Reutilizando machine_uuid existente: $machineUuid" -Level OK
    } else {
        $machineUuid = Invoke-MachineRegister -BaseUrl $resolvedApiUrl -Payload $registerPayload
        Write-Step "Maquina registrada. Machine UUID = $machineUuid" -Level OK
    }

    # 5) Persistencia/reparo
    $savedPath = Write-MachineJson `
        -MachineUuid $machineUuid `
        -Payload $registerPayload `
        -BaseUrl $resolvedApiUrl `
        -SessionId $resolvedSessionId `
        -SessionToken $resolvedSessionToken
    Write-Step "machine.json atualizado em $savedPath" -Level OK

    # 6) Instala o agente (fonte unica de verdade, vinda da API ou do repositorio)
    $agentDest = Join-Path $SyncLabDir 'SyncLab-Agent.ps1'
    Install-SyncLabAgent -DestinationPath $agentDest

    # 7) O proprio agente registra as duas tarefas agendadas e envia o primeiro
    #    heartbeat. A partir daqui a maquina se mantem sozinha: as tarefas se
    #    reparam mutuamente e o agente se re-registra na API se for apagado do banco.
    Install-SyncLabTasksViaAgent -AgentPath $agentDest

    # 8) Conferir o resultado real -- o bug antigo criava a tarefa "com sucesso"
    #    porem sem repeticao, e ninguem checava.
    if (-not (Test-HeartbeatTaskHealthy)) {
        throw 'As tarefas agendadas nao ficaram saudaveis. A maquina nao se manteria sincronizada.'
    }

    # 9) Notifica conclusao da sessao de onboarding (se informada)
    if ($resolvedSessionId -and $resolvedSessionToken) {
        Invoke-CompleteOnboardingSession `
            -BaseUrl $resolvedApiUrl `
            -SessionId $resolvedSessionId `
            -SessionToken $resolvedSessionToken `
            -MachineUuid $machineUuid
    }

    Write-Step '=== SyncLab Setup concluido com sucesso ===' -Level OK
    Write-Step "Machine UUID = $machineUuid" -Level OK
    exit 0
} catch {
    Write-Step "FALHA no setup: $($_.Exception.Message)" -Level ERR
    if ($_.InvocationInfo -and $_.InvocationInfo.PositionMessage) {
        Write-Step $_.InvocationInfo.PositionMessage -Level ERR
    }
    exit 2
}
