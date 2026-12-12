# Richtet die Veroeffentlichung des Dashboards als geplante Aufgabe ein: taeglich 06:00, unsichtbar im Hintergrund.
# Das Skript arbeitet nur, wenn der Vormonat noch nicht veroeffentlicht ist (--auto), praktisch also am 1. des Monats;
# war der Laptop aus oder ist der Lauf gescheitert, holt der naechste Lauf es nach.
# Ausfuehren:  powershell -ExecutionPolicy Bypass -File scripts\install_dashboard_task.ps1
# Sofort:      Start-ScheduledTask -TaskName "Mobilithek-Dashboard"
# Pausieren:   Disable-ScheduledTask -TaskName "Mobilithek-Dashboard"   (fortsetzen: Enable-ScheduledTask)

$ErrorActionPreference = "Stop"
$root   = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root ".venv\Scripts\pythonw.exe"
$script = Join-Path $root "scripts\dashboard_veroeffentlichen.py"

$action   = New-ScheduledTaskAction -Execute $python -Argument "-X utf8 `"$script`" --auto" -WorkingDirectory $root
$trigger  = New-ScheduledTaskTrigger -Daily -At "06:00"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -StartWhenAvailable -RunOnlyIfNetworkAvailable -MultipleInstances IgnoreNew `
            -ExecutionTimeLimit (New-TimeSpan -Hours 2)

Register-ScheduledTask -TaskName "Mobilithek-Dashboard" -Action $action -Trigger $trigger `
    -Settings $settings -Description "Baut das Dashboard mit dem Vormonat und veroeffentlicht es auf GitHub Pages" -Force | Out-Null

Write-Host "Aufgabe 'Mobilithek-Dashboard' eingerichtet (taeglich 06:00, arbeitet nur bei neuem Vormonat). Protokoll: logs\dashboard.log"
