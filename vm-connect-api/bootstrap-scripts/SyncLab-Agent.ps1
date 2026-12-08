# SyncLab Agent - mantem a maquina permanentemente sincronizada com o servidor SyncLab.
#
# Fonte unica de verdade do agente. E gravado pelo SyncLab-Setup.ps1 em
# C:\ProgramData\SyncLab\SyncLab-Agent.ps1 e executado por duas Tarefas Agendadas:
#
#   SyncLab.Heartbeat -> -Mode Heartbeat (boot + logon + a cada N min + mudanca de rede)
#   SyncLab.Watchdog  -> -Mode Watchdog  (boot + diariamente as 03:00)
#
# A cada execucao o agente reafirma as DUAS tarefas. Apagar qualquer uma delas e
# reparado sozinho no ciclo seguinte: por isso uma unica instalacao basta.
#
# Execucao manual (diagnostico):
#   PowerShell -ExecutionPolicy Bypass -File .\SyncLab-Agent.ps1 -Mode Watchdog -Verbose
#
# Compatibilidade: Windows PowerShell 5.1 (nao usar '??', '?.' nem ternario).

[CmdletBinding()]
param(
    [ValidateSet('Heartbeat', 'Watchdog', 'Install')]
    [string]$Mode = 'Heartbeat',

    [string]$SyncLabDir = 'C:\ProgramData\SyncLab',
    [string]$ApiBaseUrl,

    [ValidateRange(1, 60)]
    [int]$IntervalMinutes = 2,

    [int]$MaxRetries = 3,
    [int]$BaseDelaySeconds = 2,
    [int]$LogRetentionDays = 14,

    [switch]$ForceTaskReinstall
)

$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'

$script:AgentVersion      = '2.0.0'
$script:TaskHeartbeatName = 'SyncLab.Heartbeat'
$script:TaskWatchdogName  = 'SyncLab.Watchdog'

$script:AgentPath     = Join-Path $SyncLabDir 'SyncLab-Agent.ps1'
$script:MachineJson   = Join-Path $SyncLabDir 'machine.json'
$script:StatePath     = Join-Path $SyncLabDir 'state.json'
$script:TasksDir      = Join-Path $SyncLabDir 'tasks'
$script:LogsDir       = Join-Path $SyncLabDir 'logs'

# -----------------------------------------------------------------------------
# Log
# -----------------------------------------------------------------------------

function Get-LogFilePath {
    if (-not (Test-Path -LiteralPath $script:LogsDir)) {
        try {
            New-Item -ItemType Directory -Path $script:LogsDir -Force -ErrorAction Stop | Out-Null
        } catch {
            return $null
        }
    }
    return Join-Path $script:LogsDir ("agent_{0}.log" -f (Get-Date -Format 'yyyyMM'))
}

function Write-Log {
    param(
        [string]$Message,
        [ValidateSet('INFO', 'OK', 'WARN', 'ERR')]
        [string]$Level = 'INFO'
    )
    $line = "[{0}] [{1}] [{2}] {3}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Level, $Mode, $Message
    Write-Verbose $line
    if ($Level -ne 'INFO' -or $VerbosePreference -eq 'Continue') {
        Write-Host $line
    }
    $path = Get-LogFilePath
    if ($path) {
        try {
            Add-Content -LiteralPath $path -Value $line -Encoding UTF8 -ErrorAction SilentlyContinue
        } catch {}
    }
}

function Remove-StaleLogs {
    # A cada 2 minutos o agente roda ~720x/dia. Sem rotacao o disco enche.
    if (-not (Test-Path -LiteralPath $script:LogsDir)) { return }
    $cutoff = (Get-Date).AddDays(-$LogRetentionDays)
    try {
        Get-ChildItem -LiteralPath $script:LogsDir -Filter '*.log' -ErrorAction Stop |
            Where-Object { $_.LastWriteTime -lt $cutoff } |
            Remove-Item -Force -ErrorAction SilentlyContinue
    } catch {}
}

# -----------------------------------------------------------------------------
# Utilitarios
# -----------------------------------------------------------------------------

function New-DirectoryIfMissing {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) {
        New-Item -ItemType Directory -Path $Path -Force -ErrorAction Stop | Out-Null
    }
}

function Set-ProtectedAcl {
    param([string]$LiteralPath)
    try {
        # SIDs em vez de nomes: 'Administrators' nao existe em Windows pt-BR.
        icacls.exe $LiteralPath /inheritance:r /grant '*S-1-5-32-544:F' /grant '*S-1-5-18:F' 2>&1 | Out-Null
    } catch {}
}

function ConvertTo-IsoUtc {
    param([datetime]$Value)
    return $Value.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ss.fffZ')
}

# -----------------------------------------------------------------------------
# Coleta de dados da maquina
# -----------------------------------------------------------------------------

function Get-MachineHostname {
    try {
        return [System.Net.Dns]::GetHostEntry([string]$env:COMPUTERNAME).HostName
    } catch {
        return [string]$env:COMPUTERNAME
    }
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
    return [string]$iface.MACAddress
}

function Get-MachineOsInfo {
    $os = Get-CimInstance -ClassName Win32_OperatingSystem -ErrorAction Stop
    $caption = [string]$os.Caption
    $version = [string]$os.Version
    if (-not $version) { $version = [string]$os.BuildNumber }
    return @($caption, $version)
}

function Get-MachineFacts {
    $osInfo = Get-MachineOsInfo
    return [ordered]@{
        hostname = Get-MachineHostname
        ip       = Get-MachineIpAddress
        mac      = Get-MachineMacAddress
        os       = $osInfo[0]
        version  = $osInfo[1]
    }
}

# -----------------------------------------------------------------------------
# Estado local
# -----------------------------------------------------------------------------

function Read-MachineState {
    if (-not (Test-Path -LiteralPath $script:MachineJson)) {
        throw "Arquivo de configuracao nao existe: $($script:MachineJson)"
    }
    $raw = Get-Content -LiteralPath $script:MachineJson -Raw -Encoding UTF8 -ErrorAction Stop
    $data = $raw | ConvertFrom-Json -ErrorAction Stop
    if (-not $data -or -not $data.machine_uuid) {
        throw 'machine.json nao contem machine_uuid.'
    }
    return $data
}

function Read-AgentState {
    if (-not (Test-Path -LiteralPath $script:StatePath)) { return $null }
    try {
        return (Get-Content -LiteralPath $script:StatePath -Raw -Encoding UTF8 -ErrorAction Stop |
            ConvertFrom-Json -ErrorAction Stop)
    } catch {
        return $null
    }
}

function Write-AgentState {
    param([hashtable]$State)
    try {
        $State | ConvertTo-Json -Depth 5 |
            Set-Content -LiteralPath $script:StatePath -Encoding UTF8 -ErrorAction Stop
    } catch {}
}

function Resolve-ApiBaseUrl {
    param($MachineState)
    if ($ApiBaseUrl) { return $ApiBaseUrl.TrimEnd('/') }
    if ($MachineState -and $MachineState.api_base_url) {
        return ([string]$MachineState.api_base_url).TrimEnd('/')
    }
    if ($env:SYNCLAB_API_BASE_URL) { return $env:SYNCLAB_API_BASE_URL.TrimEnd('/') }
    throw 'Nenhuma URL da API SyncLab encontrada (machine.json nem variavel de ambiente).'
}

# -----------------------------------------------------------------------------
# Tarefas Agendadas - XML
#
# O XML e o unico jeito confiavel no PowerShell 5.1 de obter repeticao INFINITA:
# basta omitir <Duration> dentro de <Repetition>. Manipular
# $trigger.Repetition.Interval num gatilho de New-ScheduledTaskTrigger lanca
# excecao no PS 5.1 e a tarefa acaba registrada sem repeticao nenhuma.
# -----------------------------------------------------------------------------

function Get-TaskStamp {
    # Gravado em <Description>. Serve de deteccao de drift: se mudar, reinstala.
    param([string]$TaskName)
    return "SyncLab agent v$($script:AgentVersion) | $TaskName | interval=PT${IntervalMinutes}M"
}

function Get-CommonTaskXmlParts {
    return [ordered]@{
        Principals = @'
  <Principals>
    <Principal id="Author">
      <UserId>S-1-5-18</UserId>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
'@
        Settings = @'
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>true</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT5M</ExecutionTimeLimit>
    <Priority>7</Priority>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>3</Count>
    </RestartOnFailure>
  </Settings>
'@
    }
}

function New-HeartbeatTaskXml {
    $desc = Get-TaskStamp -TaskName $script:TaskHeartbeatName
    # O -IntervalMinutes vai gravado na acao: sem ele, as execucoes seguintes
    # assumiriam o default, calculariam outro selo e re-registrariam a tarefa a
    # cada ciclo quando o instalador usasse um intervalo diferente.
    $taskArgs = "-ExecutionPolicy Bypass -NoProfile -NonInteractive -WindowStyle Hidden -File `"$($script:AgentPath)`" -Mode Heartbeat -IntervalMinutes $IntervalMinutes"
    $parts = Get-CommonTaskXmlParts
    $rep = "      <Repetition>`r`n        <Interval>PT${IntervalMinutes}M</Interval>`r`n        <StopAtDurationEnd>false</StopAtDurationEnd>`r`n      </Repetition>"

    # ATENCAO: <Repetition> SEM <Duration> = repete para sempre.
    # Era exatamente o <Duration>PT23H59M</Duration> que fazia o agente antigo
    # parar de reportar depois de ~24h e exigir reinstalacao.
    return @"
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Author>SyncLab</Author>
    <Description>$desc</Description>
    <URI>\$($script:TaskHeartbeatName)</URI>
  </RegistrationInfo>
  <Triggers>
    <BootTrigger>
$rep
      <Enabled>true</Enabled>
      <Delay>PT30S</Delay>
    </BootTrigger>
    <TimeTrigger>
$rep
      <StartBoundary>2020-01-01T00:00:00</StartBoundary>
      <Enabled>true</Enabled>
    </TimeTrigger>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <Delay>PT15S</Delay>
    </LogonTrigger>
    <EventTrigger>
      <Enabled>true</Enabled>
      <Subscription>&lt;QueryList&gt;&lt;Query Id="0" Path="Microsoft-Windows-NetworkProfile/Operational"&gt;&lt;Select Path="Microsoft-Windows-NetworkProfile/Operational"&gt;*[System[EventID=10000]]&lt;/Select&gt;&lt;/Query&gt;&lt;/QueryList&gt;</Subscription>
      <Delay>PT10S</Delay>
    </EventTrigger>
  </Triggers>
$($parts.Principals)$($parts.Settings)  <Actions Context="Author">
    <Exec>
      <Command>powershell.exe</Command>
      <Arguments>$taskArgs</Arguments>
    </Exec>
  </Actions>
</Task>
"@
}

function New-WatchdogTaskXml {
    $desc = Get-TaskStamp -TaskName $script:TaskWatchdogName
    $taskArgs = "-ExecutionPolicy Bypass -NoProfile -NonInteractive -WindowStyle Hidden -File `"$($script:AgentPath)`" -Mode Watchdog -IntervalMinutes $IntervalMinutes"
    $parts = Get-CommonTaskXmlParts

    return @"
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Author>SyncLab</Author>
    <Description>$desc</Description>
    <URI>\$($script:TaskWatchdogName)</URI>
  </RegistrationInfo>
  <Triggers>
    <BootTrigger>
      <Enabled>true</Enabled>
      <Delay>PT2M</Delay>
    </BootTrigger>
    <CalendarTrigger>
      <StartBoundary>2020-01-01T03:00:00</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByDay>
        <DaysInterval>1</DaysInterval>
      </ScheduleByDay>
    </CalendarTrigger>
  </Triggers>
$($parts.Principals)$($parts.Settings)  <Actions Context="Author">
    <Exec>
      <Command>powershell.exe</Command>
      <Arguments>$taskArgs</Arguments>
    </Exec>
  </Actions>
</Task>
"@
}

function Register-SyncLabTask {
    param([string]$TaskName, [string]$Xml)

    New-DirectoryIfMissing -Path $script:TasksDir
    $xmlPath = Join-Path $script:TasksDir "$TaskName.xml"
    # schtasks.exe /XML exige UTF-16; e e desse arquivo que o auto-reparo recria a tarefa.
    Set-Content -LiteralPath $xmlPath -Value $Xml -Encoding Unicode -ErrorAction Stop

    try {
        Register-ScheduledTask -TaskName $TaskName -Xml $Xml -Force -ErrorAction Stop | Out-Null
        Write-Log "Tarefa '$TaskName' registrada via Register-ScheduledTask." -Level OK
        return
    } catch {
        Write-Log "Register-ScheduledTask falhou para '$TaskName': $($_.Exception.Message). Tentando schtasks.exe..." -Level WARN
    }

    $proc = Start-Process -FilePath 'schtasks.exe' `
        -ArgumentList @('/Create', '/TN', $TaskName, '/XML', "`"$xmlPath`"", '/F') `
        -NoNewWindow -PassThru -Wait -ErrorAction Stop
    if ($proc.ExitCode -ne 0) {
        throw "Falha ao registrar a tarefa '$TaskName' pelos dois metodos (schtasks exit=$($proc.ExitCode))."
    }
    Write-Log "Tarefa '$TaskName' registrada via schtasks.exe /XML." -Level OK
}

function Test-HeartbeatRepetition {
    # Verificacao que faltava no script antigo: confirmar que a repeticao ficou
    # mesmo infinita. Sem isso o bug passa despercebido -- a tarefa "registra com
    # sucesso" e simplesmente nunca repete.
    $task = Get-ScheduledTask -TaskName $script:TaskHeartbeatName -ErrorAction Stop
    $expected = "PT${IntervalMinutes}M"
    $repeating = @($task.Triggers | Where-Object { $_.Repetition -and $_.Repetition.Interval -eq $expected })
    if ($repeating.Count -eq 0) {
        throw "A tarefa '$($script:TaskHeartbeatName)' foi criada SEM repeticao de $expected."
    }
    foreach ($trigger in $repeating) {
        if ($trigger.Repetition.Duration) {
            throw "A repeticao da tarefa '$($script:TaskHeartbeatName)' tem Duration='$($trigger.Repetition.Duration)' e vai expirar. Deve ser vazia (infinita)."
        }
    }
    return $true
}

function Get-SyncLabTaskIfHealthy {
    param([string]$TaskName)
    try {
        $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction Stop
    } catch {
        return $null
    }
    if (-not $task) { return $null }
    if ($task.State -eq 'Disabled') { return $null }
    if ($task.Description -ne (Get-TaskStamp -TaskName $TaskName)) { return $null }
    return $task
}

function Install-SyncLabTasks {
    param([switch]$Force)

    $plan = @(
        @{ Name = $script:TaskHeartbeatName; Xml = { New-HeartbeatTaskXml } },
        @{ Name = $script:TaskWatchdogName;  Xml = { New-WatchdogTaskXml } }
    )
    $changed = $false
    foreach ($item in $plan) {
        if (-not $Force -and (Get-SyncLabTaskIfHealthy -TaskName $item.Name)) { continue }
        Write-Log "Tarefa '$($item.Name)' ausente, desabilitada ou desatualizada. Registrando..." -Level WARN
        Register-SyncLabTask -TaskName $item.Name -Xml (& $item.Xml)
        $changed = $true
    }
    if ($changed) {
        Test-HeartbeatRepetition | Out-Null
        Write-Log "Repeticao infinita de PT${IntervalMinutes}M confirmada em '$($script:TaskHeartbeatName)'." -Level OK
    }
    return $changed
}

# -----------------------------------------------------------------------------
# Comunicacao com a API
# -----------------------------------------------------------------------------

function Get-HttpStatusCode {
    param($ErrorRecord)
    $response = $ErrorRecord.Exception.Response
    if (-not $response) { return 0 }
    try {
        return [int]$response.StatusCode
    } catch {
        return 0
    }
}

function Invoke-SyncLabApi {
    param([string]$Uri, [hashtable]$Payload)
    $body = $Payload | ConvertTo-Json -Depth 10
    return Invoke-RestMethod -UseBasicParsing -Method Post -Uri $Uri `
        -ContentType 'application/json' -Body $body -TimeoutSec 30 -ErrorAction Stop
}

function Invoke-MachineReregister {
    # Auto-recuperacao: a maquina sumiu do banco (reset do servidor, exclusao pela
    # UI). O endpoint /machines/register faz upsert por UUID/MAC, entao reenviar o
    # machine_uuid que ja temos restaura o registro sem criar duplicata e sem
    # precisar reinstalar nada na maquina.
    param([string]$BaseUrl, [string]$MachineUuid, [hashtable]$Facts)

    Write-Log "Maquina desconhecida no servidor (404). Re-registrando uuid=$MachineUuid..." -Level WARN
    $payload = @{
        machine_uuid = $MachineUuid
        hostname     = $Facts.hostname
        ip           = $Facts.ip
        mac          = $Facts.mac
        os           = $Facts.os
        version      = $Facts.version
    }
    $response = Invoke-SyncLabApi -Uri "$BaseUrl/api/v1/machines/register" -Payload $payload
    if (-not $response -or -not $response.machine_uuid) {
        throw 'A resposta de /machines/register nao continha machine_uuid.'
    }
    Write-Log "Re-registro concluido. machine_uuid=$($response.machine_uuid)" -Level OK
    return [string]$response.machine_uuid
}

function Send-Heartbeat {
    param([string]$BaseUrl, [string]$MachineUuid, [hashtable]$Facts)

    $uri = "$BaseUrl/api/v1/machines/heartbeat"
    $payload = @{
        machine_uuid = $MachineUuid
        hostname     = $Facts.hostname
        ip           = $Facts.ip
        mac          = $Facts.mac
        os           = $Facts.os
        version      = $Facts.version
        timestamp    = ConvertTo-IsoUtc (Get-Date)
    }

    $recovered = $false
    for ($attempt = 1; $attempt -le $MaxRetries; $attempt++) {
        try {
            return (Invoke-SyncLabApi -Uri $uri -Payload $payload)
        } catch {
            $status = Get-HttpStatusCode -ErrorRecord $_

            if ($status -eq 404 -and -not $recovered) {
                $recovered = $true
                Invoke-MachineReregister -BaseUrl $BaseUrl -MachineUuid $MachineUuid -Facts $Facts | Out-Null
                continue
            }

            $msg = "Falha no heartbeat (tentativa $attempt/$MaxRetries, http=$status): $($_.Exception.Message)"
            if ($attempt -eq $MaxRetries) { throw $msg }
            Write-Log $msg -Level WARN
            Start-Sleep -Seconds ([int][math]::Pow($BaseDelaySeconds, $attempt))
        }
    }
}

# -----------------------------------------------------------------------------
# Saude local
# -----------------------------------------------------------------------------

function Assert-SshdRunning {
    # Sem isso a maquina aparece Online no painel mas recusa a conexao do Ansible.
    try {
        $svc = Get-Service -Name sshd -ErrorAction Stop
    } catch {
        Write-Log 'Servico sshd nao encontrado nesta maquina.' -Level WARN
        return
    }
    if ($svc.Status -eq 'Running') { return }
    Write-Log "Servico sshd estava '$($svc.Status)'. Iniciando..." -Level WARN
    try {
        Set-Service -Name sshd -StartupType Automatic -ErrorAction SilentlyContinue
        Start-Service -Name sshd -ErrorAction Stop
        Write-Log 'Servico sshd reiniciado.' -Level OK
    } catch {
        Write-Log "Falha ao iniciar o sshd: $($_.Exception.Message)" -Level ERR
    }
}

# -----------------------------------------------------------------------------
# Main
# -----------------------------------------------------------------------------

try {
    New-DirectoryIfMissing -Path $SyncLabDir
    New-DirectoryIfMissing -Path $script:LogsDir

    if ($Mode -eq 'Install') {
        Write-Log "=== Instalando tarefas do SyncLab (agente v$($script:AgentVersion)) ==="
        Install-SyncLabTasks -Force:$true | Out-Null
        Test-HeartbeatRepetition | Out-Null
        Write-Log 'Tarefas SyncLab.Heartbeat e SyncLab.Watchdog instaladas e verificadas.' -Level OK
    } else {
        # Reparo mutuo: toda execucao reafirma AS DUAS tarefas. E o que garante que
        # uma unica instalacao continue valendo indefinidamente.
        if (Install-SyncLabTasks -Force:$ForceTaskReinstall) {
            Write-Log 'Tarefas agendadas foram reparadas automaticamente.' -Level OK
        }
    }

    if ($Mode -eq 'Watchdog') {
        Assert-SshdRunning
        Remove-StaleLogs
    }

    $machine = Read-MachineState
    $baseUrl = Resolve-ApiBaseUrl -MachineState $machine
    $machineUuid = [string]$machine.machine_uuid
    $facts = Get-MachineFacts

    $previous = Read-AgentState
    $previousIp = $null
    if ($previous) { $previousIp = [string]$previous.last_ip }

    $result = Send-Heartbeat -BaseUrl $baseUrl -MachineUuid $machineUuid -Facts $facts

    $status = 'unknown'
    if ($result -and $result.status) { $status = [string]$result.status }

    Write-AgentState -State @{
        agent_version         = $script:AgentVersion
        machine_uuid          = $machineUuid
        api_base_url          = $baseUrl
        last_success          = ConvertTo-IsoUtc (Get-Date)
        last_ip               = $facts.ip
        last_status           = $status
        consecutive_failures  = 0
    }

    if ($previousIp -and $previousIp -ne $facts.ip) {
        Write-Log "IP alterado: $previousIp -> $($facts.ip). Inventario atualizado no servidor." -Level OK
    } elseif (-not $previousIp -or $Mode -ne 'Heartbeat') {
        Write-Log "Heartbeat OK. uuid=$machineUuid ip=$($facts.ip) status=$status" -Level OK
    }
    exit 0
} catch {
    Write-Log "FALHA: $($_.Exception.Message)" -Level ERR

    $previous = Read-AgentState
    $failures = 1
    if ($previous -and $previous.consecutive_failures) {
        $failures = [int]$previous.consecutive_failures + 1
    }
    $state = @{
        agent_version        = $script:AgentVersion
        last_error           = [string]$_.Exception.Message
        last_error_at        = ConvertTo-IsoUtc (Get-Date)
        consecutive_failures = $failures
    }
    if ($previous) {
        if ($previous.machine_uuid) { $state.machine_uuid = [string]$previous.machine_uuid }
        if ($previous.api_base_url) { $state.api_base_url = [string]$previous.api_base_url }
        if ($previous.last_success) { $state.last_success = [string]$previous.last_success }
        if ($previous.last_ip)      { $state.last_ip      = [string]$previous.last_ip }
    }
    Write-AgentState -State $state

    # Sair com 0 mantem a Tarefa Agendada com historico limpo; a proxima repeticao
    # (em $IntervalMinutes) tenta de novo. Falhas ficam registradas no state.json.
    exit 0
}
