<#
.SYNOPSIS
    Sobe (ou atualiza) o SyncLab na maquina servidora do laboratorio.

.DESCRIPTION
    - Cria o .env a partir do .env.example se ainda nao existir
    - Detecta o IP desta maquina na rede local e grava SYNCLAB_PUBLIC_URL no .env
      (e o endereco que as maquinas do laboratorio usam para falar com o servidor)
    - Libera a porta no Firewall do Windows (exige Administrador)
    - Builda a imagem e sobe o container com docker compose
    - Opcionalmente sobe o Cloudflare Tunnel para acesso externo

.EXAMPLE
    .\deploy-lab.ps1                 # sobe/atualiza na porta 8080
    .\deploy-lab.ps1 -Tunnel         # idem + link publico via Cloudflare
    .\deploy-lab.ps1 -Port 80        # usa outra porta
    .\deploy-lab.ps1 -Down           # para o SyncLab (os dados ficam no volume)
#>
[CmdletBinding()]
param(
    [int]$Port = 8080,
    [string]$ServerIp,
    [switch]$Tunnel,
    [switch]$Down
)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

$ComposeFile = 'docker-compose.lab.yml'
$EnvFile = Join-Path $PSScriptRoot '.env'
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)

function Write-Step([string]$Message) { Write-Host "[synclab] $Message" -ForegroundColor Cyan }
function Write-Warn([string]$Message) { Write-Host "[synclab] $Message" -ForegroundColor Yellow }

function Invoke-Compose([string[]]$ComposeArgs) {
    $all = @('compose', '-f', $ComposeFile)
    if ($Tunnel) { $all += @('--profile', 'tunnel') }
    # O docker escreve progresso no stderr; com 'Stop' o PowerShell 5.1 trataria isso como erro.
    $ErrorActionPreference = 'Continue'
    & docker @($all + $ComposeArgs)
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($code -ne 0) { throw "docker compose falhou (codigo $code)." }
}

function Test-PortBusy([int]$P) {
    # Ignora o proprio container do SyncLab (re-deploy na mesma porta e normal).
    $ErrorActionPreference = 'Continue'
    $owners = & docker ps --format '{{.Names}} {{.Ports}}' 2>$null |
        Where-Object { $_ -match ":$P->" -and $_ -notmatch '^synclab ' }
    $ErrorActionPreference = 'Stop'
    if ($owners) { return "container Docker: $($owners -join '; ')" }
    $conn = Get-NetTCPConnection -LocalPort $P -State Listen -ErrorAction SilentlyContinue |
        Where-Object { (Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue).ProcessName -notmatch 'docker|wslrelay|com.docker' }
    if ($conn) { return "processo PID $($conn[0].OwningProcess)" }
    return $null
}

function Set-EnvValue([string]$Key, [string]$Value) {
    $lines = @()
    if (Test-Path -LiteralPath $EnvFile) { $lines = @([IO.File]::ReadAllLines($EnvFile)) }
    $found = $false
    $lines = @($lines | ForEach-Object {
        if ($_ -match "^\s*$Key\s*=") { $found = $true; "$Key=$Value" } else { $_ }
    })
    if (-not $found) { $lines += "$Key=$Value" }
    [IO.File]::WriteAllLines($EnvFile, [string[]]$lines, $Utf8NoBom)
}

function Get-LanIp {
    # Interface com gateway padrao = placa conectada a rede do laboratorio
    # (ignora vEthernet do WSL/Hyper-V, que nao tem gateway).
    $config = Get-NetIPConfiguration |
        Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq 'Up' } |
        Select-Object -First 1
    if ($config) { return $config.IPv4Address.IPAddress | Select-Object -First 1 }
    return $null
}

# ---------- Docker ----------
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw 'Docker nao encontrado. Instale o Docker Desktop: https://www.docker.com/products/docker-desktop/'
}
$ErrorActionPreference = 'Continue'
& docker info *> $null
$dockerOk = ($LASTEXITCODE -eq 0)
$ErrorActionPreference = 'Stop'
if (-not $dockerOk) {
    throw 'O Docker Desktop nao esta rodando. Abra o Docker Desktop, espere ficar "running" e rode de novo.'
}

if ($Down) {
    Write-Step 'Parando o SyncLab...'
    $Tunnel = $true  # garante que o tunel tambem pare, se estiver de pe
    Invoke-Compose @('down')
    Write-Step 'Parado. Os dados continuam no volume "synclab-data".'
    return
}

$busy = Test-PortBusy $Port
if ($busy) {
    throw "A porta $Port ja esta em uso ($busy). Pare o que esta nela (ex.: o docker-compose.yml de desenvolvimento: 'docker compose down') ou use outra porta: .\deploy-lab.ps1 -Port 8090"
}

# ---------- .env ----------
if (-not (Test-Path -LiteralPath $EnvFile)) {
    Write-Step 'Criando .env a partir do .env.example...'
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot '.env.example') -Destination $EnvFile
    Write-Warn 'Revise o .env (ex.: OPENAI_API_KEY) e rode o script de novo se precisar.'
}

if (-not $ServerIp) { $ServerIp = Get-LanIp }
if (-not $ServerIp) {
    throw 'Nao consegui detectar o IP da rede local. Informe manualmente: .\deploy-lab.ps1 -ServerIp 192.168.0.10'
}
$PublicUrl = if ($Port -eq 80) { "http://$ServerIp" } else { "http://${ServerIp}:$Port" }

Set-EnvValue 'SYNCLAB_PORT' "$Port"
Set-EnvValue 'SYNCLAB_PUBLIC_URL' $PublicUrl
Write-Step "IP do servidor na rede local: $ServerIp"

# ---------- Firewall ----------
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
$ruleName = "SyncLab (TCP $Port)"
if ($isAdmin) {
    if (-not (Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue)) {
        Write-Step "Liberando a porta $Port no Firewall do Windows..."
        New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Protocol TCP `
            -LocalPort $Port -Action Allow -Profile Any | Out-Null
    }
} else {
    Write-Warn "Sem privilegio de Administrador: nao foi possivel liberar a porta $Port no firewall."
    Write-Warn 'As maquinas do laboratorio podem nao conseguir conectar. Rode o PowerShell como Administrador.'
}

# ---------- Build + subida ----------
Write-Step 'Buildando a imagem e subindo o container (a primeira vez demora alguns minutos)...'
Invoke-Compose @('up', '-d', '--build', '--remove-orphans')

Write-Step 'Aguardando o SyncLab responder...'
$healthy = $false
for ($i = 0; $i -lt 40; $i++) {
    try {
        $resp = Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 "http://localhost:$Port/health"
        if ($resp.StatusCode -eq 200) { $healthy = $true; break }
    } catch { }
    Start-Sleep -Seconds 3
}
if (-not $healthy) {
    Write-Warn 'O SyncLab nao respondeu a tempo. Veja os logs com:'
    Write-Warn "  docker compose -f $ComposeFile logs -f synclab"
    exit 1
}

Write-Host ''
Write-Step 'SyncLab no ar!'
Write-Host "  Neste computador:          http://localhost:$Port"
Write-Host "  Na rede do laboratorio:    $PublicUrl"

if ($Tunnel) {
    Write-Step 'Procurando o link publico do Cloudflare Tunnel...'
    $tunnelUrl = $null
    $ErrorActionPreference = 'Continue'
    for ($i = 0; $i -lt 20 -and -not $tunnelUrl; $i++) {
        # cloudflared escreve os logs no stderr
        $logs = (& docker logs synclab-tunnel 2>&1 | ForEach-Object { "$_" }) -join "`n"
        $m = [regex]::Match($logs, 'https://[a-z0-9-]+\.trycloudflare\.com')
        if ($m.Success) { $tunnelUrl = $m.Value } else { Start-Sleep -Seconds 3 }
    }
    if ($tunnelUrl) {
        Write-Host "  Acesso externo (HTTPS):    $tunnelUrl"
        Write-Warn 'O link externo muda sempre que o tunel reinicia.'
    } else {
        Write-Warn 'Link do tunel ainda nao apareceu. Veja: docker logs synclab-tunnel'
    }
}

Write-Host ''
Write-Host 'No primeiro acesso, crie sua conta pela tela de cadastro do painel.'
