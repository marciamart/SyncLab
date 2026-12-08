<#
.SYNOPSIS
Remove tudo do SyncLab de uma VM Windows (cliente/laboratório) para refazer
o registro do zero:
  - Tarefa agendada SyncLab.Heartbeat
  - Diretório C:\ProgramData\SyncLab (machine.json, heartbeat, logs)
  - Chave publica em administrators_authorized_keys do SyncLab
  - Variaveis de ambiente locais SYNCLAB_*

Requer: PowerShell executado COMO ADMINISTRADOR.

.DESCRIPTION
Usado quando:
  - O backend foi recriado (banco apagado) e a VM tem machine.json antigo.
  - O usuario quer refazer o onboarding do zero sem duplicatas.
  - O setup anterior ficou com estado corrompido (heartbeat exit=3, 404).

O script NAO desinstala OpenSSH Server (para nao remover recurso do SO sem
pedido explicito). Se quiser remover tambem, use -RemoveOpenSSH.

.EXAMPLE
  # Modo seguro (simula tudo, nao apaga nada). Mostra o que seria removido.
  .\SyncLab-Cleanup.ps1 -WhatIf

  # Executa de fato (precisa de Admin). Pede confirmacao por padrao.
  .\SyncLab-Cleanup.ps1

  # Executa sem confirmacao (quieto). Utl em automacoes.
  .\SyncLab-Cleanup.ps1 -Force

  # Remove tambem o OpenSSH Server (se a VM vai passar por setup completo).
  .\SyncLab-Cleanup.ps1 -RemoveOpenSSH -Force
#>

[CmdletBinding(
    SupportsShouldProcess = $true,
    ConfirmImpact = "High"
)]
param(
    [Parameter(Mandatory = $false)]
    [switch]$RemoveOpenSSH,

    [Parameter(Mandatory = $false)]
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$SYNC_LAB_DIR = "C:\ProgramData\SyncLab"
$SSH_PROGRAM_DATA = "C:\ProgramData\ssh"
$ADMIN_KEYS = Join-Path $SSH_PROGRAM_DATA "administrators_authorized_keys"
# As duas tarefas se recriam mutuamente: se o Watchdog sobreviver, ele ressuscita
# o Heartbeat e o reset nao acontece. Por isso as duas saem juntas.
$TASK_NAMES = @("SyncLab.Heartbeat", "SyncLab.Watchdog")
$ENV_PREFIX = "SYNCLAB_"

# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------

function Write-Step {
    param(
        [string]$Message,
        [ValidateSet("INFO", "OK", "WARN", "ERR", "WHATIF")]
        [string]$Level = "INFO"
    )
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    switch ($Level) {
        "OK"     { Write-Host "[$ts] [ OK  ] $Message" -ForegroundColor Green }
        "WARN"   { Write-Host "[$ts] [WARN ] $Message" -ForegroundColor Yellow }
        "ERR"    { Write-Host "[$ts] [ ERR ] $Message" -ForegroundColor Red }
        "WHATIF" { Write-Host "[$ts] [ ??? ] $Message" -ForegroundColor DarkCyan }
        default  { Write-Host "[$ts] [INFO ] $Message" -ForegroundColor Cyan }
    }
}

function Test-IsAdmin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($id)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Invoke-IfChanged {
    param(
        [string]$Label,
        [scriptblock]$Action,
        [scriptblock]$Check = $null
    )
    if ($Check -ne $null -and -not (& $Check)) {
        Write-Step "$Label (ja estava limpo, nada a fazer)." -Level OK
        return
    }
    if (-not $PSCmdlet.ShouldProcess($Label, "executar limpeza")) {
        Write-Step "SKIP: $Label (ShouldProcess = false)." -Level WHATIF
        return
    }
    try {
        & $Action
        Write-Step "$Label OK." -Level OK
    } catch {
        Write-Step "$Label FALHOU: $($_.Exception.Message)" -Level ERR
        $script:GlobalHadErrors = $true
    }
}

# -----------------------------------------------------------------------------
# Pre-flight
# -----------------------------------------------------------------------------

$script:GlobalHadErrors = $false

try {
    Write-Step "=== SyncLab Cleanup iniciado ===" -Level INFO
    if ($Force -and -not $ConfirmPreference -eq "None") {
        # -Force: baixa confirmacao a nao
        $ConfirmPreference = "None"
    }
    if (-not (Test-IsAdmin)) {
        Write-Step "Este script deve ser executado COMO ADMINISTRADOR." -Level ERR
        exit 4
    }
    Write-Step "Execucao privilegiada confirmada." -Level OK
    Write-Step "Diretorio SyncLab alvo: $SYNC_LAB_DIR"
    Write-Step "Tarefas agendadas alvo: $($TASK_NAMES -join ', ')"
    Write-Step "Arquivo SSH alvo      : $ADMIN_KEYS"
    Write-Step "Remover OpenSSH?      : $(if ($RemoveOpenSSH) { 'SIM (-RemoveOpenSSH)' } else { 'NAO (padrao)' })"
    Write-Step "Force / sem prompt?   : $(if ($Force) { 'SIM' } else { 'NAO (confirma interativa)' })"
    Write-Step "WhatIf (so simula)?   : $(if ($WhatIfPreference) { 'SIM' } else { 'NAO' })"
    Write-Host ""

    # 1) Scheduled Tasks -------------------------------------------------------
    foreach ($taskName in $TASK_NAMES) {
        Invoke-IfChanged `
            -Label "Remove tarefa agendada '$taskName'" `
            -Check {
                try { $null -ne (Get-ScheduledTask -TaskName $taskName -ErrorAction Stop) }
                catch { $false }
            } `
            -Action {
                Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction Stop
            }
    }

    # 2) Diretorio SyncLab -----------------------------------------------------
    Invoke-IfChanged `
        -Label "Apaga diretorio '$SYNC_LAB_DIR' (machine.json, heartbeat, logs)" `
        -Check { Test-Path -LiteralPath $SYNC_LAB_DIR } `
        -Action {
            $removalOk = $false
            $lastErr = $null
            try {
                Stop-Service -Name sshd -Force -ErrorAction SilentlyContinue
            } catch { }
            try {
                if (Get-Command "Stop-ScheduledTask" -ErrorAction SilentlyContinue) {
                    foreach ($taskName in $TASK_NAMES) {
                        Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
                    }
                }
            } catch { }
            Start-Sleep -Milliseconds 500
            try {
                $admGroup = "BUILTIN\Administrators"
                if (Get-Command "icacls.exe" -ErrorAction SilentlyContinue) {
                    $aclArg = "${admGroup}:(OI)(CI)F"
                    & icacls.exe """$SYNC_LAB_DIR""" /grant """$aclArg""" /T /C 2>&1 | Out-Null
                }
            } catch { }
            try {
                $items = Get-ChildItem -LiteralPath $SYNC_LAB_DIR -Recurse -Force -ErrorAction SilentlyContinue |
                    Sort-Object FullName -Descending
                foreach ($item in $items) {
                    try {
                        Remove-Item -LiteralPath $item.FullName -Force -Recurse -ErrorAction SilentlyContinue
                    } catch { }
                }
            } catch { }
            try {
                Remove-Item -LiteralPath $SYNC_LAB_DIR -Force -Recurse -ErrorAction Stop
                $removalOk = $true
            } catch {
                $lastErr = $_.Exception
                $removalOk = $false
            }
            if (-not $removalOk -and (Test-Path -LiteralPath $SYNC_LAB_DIR)) {
                try {
                    $stamp = Get-Date -Format "yyyyMMdd_HHmmss"
                    $newName = "SyncLab_OLD_${stamp}"
                    Rename-Item -LiteralPath $SYNC_LAB_DIR -NewName $newName -Force -ErrorAction Stop
                    Write-Step "Pasta estava travada (logs em uso?); renomeada para '$newName' (OK; proximo setup cria pasta limpa)." -Level WARN
                    $removalOk = $true
                } catch {
                    if ($null -ne $lastErr) {
                        throw "Remocao falhou (access denied). Tente fechar o SyncLab Service, arquivos abertos no C:\ProgramData\SyncLab e re-executar como Admin. Erro: $($lastErr.Message)"
                    } else {
                        throw
                    }
                }
            }
        }

    # 3) administrators_authorized_keys (apenas se contem SyncLab) ------------
    Invoke-IfChanged `
        -Label "Remove chave publica do SyncLab em '$ADMIN_KEYS'" `
        -Check {
            if (-not (Test-Path -LiteralPath $ADMIN_KEYS)) { return $false }
            # Deixa o usuario decidir se quer remover SO as linhas SyncLab ou
            # o arquivo inteiro. Default = arquivo inteiro (recomendado p/ lab).
            return $true
        } `
        -Action {
            try {
                # Estrategia conservadora: se o arquivo nao tem nada alem de
                # SyncLab (nenhuma linha sem "SyncLab" ou comentario), apaga
                # o arquivo inteiro. Se existem outras chaves, remove apenas
                # as linhas que contem marcador SyncLab ou a unica linha
                # quando coincidir com a chave publica do servidor.
                $raw = Get-Content -LiteralPath $ADMIN_KEYS -Raw -Encoding UTF8 -ErrorAction Stop
                $lines = @($raw -split "`r?`n" | Where-Object { $_.Trim().Length -gt 0 })
                if ($lines.Count -eq 0) {
                    Remove-Item -LiteralPath $ADMIN_KEYS -Force -ErrorAction Stop
                    return
                }
                $hasOther = $false
                foreach ($l in $lines) {
                    if ($l -match '^\s*#') { continue }
                    if ($l -match 'SyncLab|synclab|synclab\.local') { continue }
                    $hasOther = $true; break
                }
                if (-not $hasOther) {
                    Remove-Item -LiteralPath $ADMIN_KEYS -Force -ErrorAction Stop
                } else {
                    Write-Step "administrators_authorized_keys contem chaves alheias -> removendo apenas linhas SyncLab." -Level WARN
                    $kept = @($raw -split "`r?`n" | Where-Object {
                        -not ($_ -match 'SyncLab|synclab|synclab\.local')
                    })
                    Set-Content -LiteralPath $ADMIN_KEYS -Value ($kept -join "`r`n") -Encoding UTF8 -ErrorAction Stop
                }
            } catch {
                # Se nao conseguiu analisar, apaga direto (Setup baixa a chave de novo).
                Remove-Item -LiteralPath $ADMIN_KEYS -Force -ErrorAction SilentlyContinue
            }
        }

    # 4) Variaveis de ambiente -------------------------------------------------
    Invoke-IfChanged `
        -Label "Remove variaveis de ambiente $ENV_PREFIX* (Process/User/Machine)" `
        -Check {
            $any = $false
            foreach ($scope in @("Process", "User", "Machine")) {
                try {
                    $vars = [Environment]::GetEnvironmentVariables($scope)
                    if ($vars.Keys | Where-Object { $_ -like "$ENV_PREFIX*" }) { $any = $true; break }
                } catch { }
            }
            return $any
        } `
        -Action {
            foreach ($scope in @("Process", "User", "Machine")) {
                try {
                    $vars = [Environment]::GetEnvironmentVariables($scope)
                    foreach ($k in @($vars.Keys | Where-Object { $_ -like "$ENV_PREFIX*" })) {
                        [Environment]::SetEnvironmentVariable($k, $null, $scope)
                    }
                } catch { }
            }
        }

    # 5) (OPCIONAL) Remove OpenSSH Server -------------------------------------
    if ($RemoveOpenSSH) {
        Invoke-IfChanged `
            -Label "Remove OpenSSH Server (capability Windows + spooler service)" `
            -Check {
                $cap = Get-WindowsCapability -Online -ErrorAction Stop |
                    Where-Object { $_.Name -like "OpenSSH.Server~~~~0.0.1.0" } |
                    Select-Object -First 1
                return ($cap -and $cap.State -eq "Installed")
            } `
            -Action {
                try {
                    Stop-Service sshd -Force -ErrorAction SilentlyContinue
                } catch { }
                try {
                    Remove-WindowsCapability -Online -Name "OpenSSH.Server~~~~0.0.1.0" -ErrorAction Stop | Out-Null
                } catch {
                    Write-Step "Nao foi possivel remover via Capability; tentando Uninstall-WindowsFeature." -Level WARN
                    try {
                        Uninstall-WindowsFeature -Name OpenSSH-Server -ErrorAction Stop | Out-Null
                    } catch {
                        throw "OpenSSH Server nao pode ser removido automaticamente: $_"
                    }
                }
            }
    }

    # -------------------------------------------------------------------------
    # Final
    # -------------------------------------------------------------------------
    Write-Host ""
    if ($GlobalHadErrors) {
        Write-Step "=== Cleanup CONCLUIDO com AVISOS (consulte linhas [ ERR ] acima). ===" -Level WARN
        exit 1
    }
    Write-Step "=== Cleanup CONCLUIDO com sucesso ===" -Level OK
    Write-Step "Agora basta baixar um novo SyncLab-Setup.ps1 no frontend (/onboarding) e executar como Administrador." -Level INFO
    exit 0
} catch {
    Write-Step "FALHA CRITICA: $($_.Exception.Message)" -Level ERR
    if ($_.InvocationInfo -and $_.InvocationInfo.PositionMessage) {
        Write-Step $_.InvocationInfo.PositionMessage -Level ERR
    }
    exit 2
}