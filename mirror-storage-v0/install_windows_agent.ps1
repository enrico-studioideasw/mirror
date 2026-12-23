$ErrorActionPreference = 'Stop'

$python = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\python.exe'
$script = Join-Path $env:USERPROFILE 'mirror_agent.py'
$config = Join-Path $env:USERPROFILE 'windows-agent.json'
$user = (whoami).Trim()

if (-not (Test-Path $python)) { throw "Python non trovato: $python" }
if (-not (Test-Path $script)) { throw "Agente non trovato: $script" }
if (-not (Test-Path $config)) { throw "Configurazione non trovata: $config" }

if (-not (Get-NetFirewallRule -DisplayName 'MIRROR Agent V0' -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule `
        -DisplayName 'MIRROR Agent V0' `
        -Direction Inbound `
        -Action Allow `
        -Protocol TCP `
        -LocalPort 8765 `
        -RemoteAddress LocalSubnet | Out-Null
}

$action = New-ScheduledTaskAction `
    -Execute $python `
    -Argument "`"$script`" --config `"$config`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$principal = New-ScheduledTaskPrincipal `
    -UserId $user `
    -LogonType Interactive `
    -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1)

Register-ScheduledTask `
    -TaskName 'MIRROR Agent' `
    -Action $action `
    -Trigger $trigger `
    -Principal $principal `
    -Settings $settings `
    -Force | Out-Null

Start-ScheduledTask -TaskName 'MIRROR Agent'
Start-Sleep -Seconds 2
Get-ScheduledTask -TaskName 'MIRROR Agent' |
    Select-Object TaskName, State
