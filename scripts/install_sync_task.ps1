# Richtet den Abgleich VM -> Laptop als geplante Aufgabe ein: alle 30 Minuten, unsichtbar im Hintergrund.
# Laeuft nur, solange der Laptop an ist; verpasste Laeufe werden beim Einschalten nachgeholt.
# Ausfuehren:  powershell -ExecutionPolicy Bypass -File scripts\install_sync_task.ps1
# Pausieren:   Disable-ScheduledTask -TaskName "Mobilithek-Sync"   (fortsetzen: Enable-ScheduledTask)

$ErrorActionPreference = "Stop"
$root   = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root ".venv\Scripts\pythonw.exe"
$script = Join-Path $root "scripts\sync_vm.py"

$action   = New-ScheduledTaskAction -Execute $python -Argument "`"$script`"" -WorkingDirectory $root
$trigger  = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(2) `
            -RepetitionInterval (New-TimeSpan -Minutes 30) -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -StartWhenAvailable -RunOnlyIfNetworkAvailable -MultipleInstances IgnoreNew `
            -ExecutionTimeLimit (New-TimeSpan -Hours 2)

Register-ScheduledTask -TaskName "Mobilithek-Sync" -Action $action -Trigger $trigger `
    -Settings $settings -Description "Holt Rohdaten und Tabellen von der Cloud-VM (db\)" -Force | Out-Null

Write-Host "Aufgabe 'Mobilithek-Sync' eingerichtet (alle 30 Minuten). Protokoll: logs\sync.log"
