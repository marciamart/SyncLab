<#
.SYNOPSIS
  Sobe o SyncLab em MODO DEMONSTRACAO (para gravar video), sem VMs reais.

.DESCRIPTION
  - Backend (FastAPI) com SYNCLAB_DEMO_MODE=true e dados isolados em .\demo-data
    (nao toca no banco real nem nos CSVs da avaliacao).
  - Frontend (Vite) em http://localhost:5173
  - Usuario pronto: SIAPE 1234567 / senha demo12345
  Sincronizacoes, Mini Agent e heartbeats das VMs sao SIMULADOS.

.PARAMETER Reset
  Apaga .\demo-data antes de subir (comeca com dados limpos).

.EXAMPLE
  .\run-demo.ps1 -Reset
#>
param(
    [switch]$Reset
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$data = Join-Path $root "demo-data"

if ($Reset -and (Test-Path $data)) {
    Write-Host "Apagando dados demo anteriores em $data ..."
    Remove-Item -Recurse -Force $data
}
New-Item -ItemType Directory -Force $data | Out-Null

$env:SYNCLAB_DEMO_MODE = "true"
$env:SYNCLAB_EVAL_MODE = "false"
$env:SYNCLAB_DB_FILE = Join-Path $data "demo.db"
$env:SYNCLAB_INVENTORY_DIR = Join-Path $data "inventory"
$env:SYNCLAB_PLAYBOOKS_DIR = Join-Path $data "playbooks"
$env:SYNCLAB_LOGS_DIR = Join-Path $data "logs"
$env:SYNCLAB_SSH_DIR = Join-Path $data "ssh"
$env:SYNCLAB_METRICS_DIR = Join-Path $data "metrics"
$env:VITE_API_BASE_URL = "http://127.0.0.1:8000"

$api = Join-Path $root "vm-connect-api"
$hub = Join-Path $root "vm-connect-hub"

Write-Host "Iniciando backend (modo demo) em http://127.0.0.1:8000 ..."
Start-Process powershell -WorkingDirectory $api -ArgumentList @(
    "-NoExit", "-Command", "python -m uvicorn app.main:app --host 127.0.0.1 --port 8000"
)

Write-Host "Iniciando frontend em http://localhost:5173 ..."
Start-Process powershell -WorkingDirectory $hub -ArgumentList @(
    "-NoExit", "-Command", "npm run dev -- --port 5173 --strictPort"
)

Start-Sleep -Seconds 8
Start-Process "http://localhost:5173"

Write-Host ""
Write-Host "==============================================="
Write-Host " SyncLab - MODO DEMO"
Write-Host " URL:   http://localhost:5173"
Write-Host " SIAPE: 1234567"
Write-Host " Senha: demo12345"
Write-Host " Para encerrar, feche as duas janelas abertas."
Write-Host "==============================================="
