# Richtet die Sicherung auf die externe Festplatte als geplante Aufgabe ein: Pruefung alle 15 Minuten, unsichtbar im Hintergrund.
# Laeuft nur, solange der Laptop an ist; verpasste Laeufe werden beim Einschalten nachgeholt.
# Ausfuehren:  powershell -ExecutionPolicy Bypass -File scripts\install_sicherung_task.ps1
# Pausieren:   Disable-ScheduledTask -TaskName "Mobilithek-Sicherung"   (fortsetzen: Enable-ScheduledTask)

$ErrorActionPreference = "Stop"
$root   = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root ".venv\Scripts\pythonw.exe"
$script = Join-Path $root "scripts\sicherung.py"

$action   = New-ScheduledTaskAction -Execute $python -Argument "`"$script`"" -WorkingDirectory $root
$trigger  = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(2) `
            -RepetitionInterval (New-TimeSpan -Minutes 15) -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -StartWhenAvailable -MultipleInstances IgnoreNew `
            -ExecutionTimeLimit (New-TimeSpan -Hours 2)

Register-ScheduledTask -TaskName "Mobilithek-Sicherung" -Action $action -Trigger $trigger `
    -Settings $settings -Description "Sichert den Code alle 7 Tage auf die externe Festplatte, erinnert ans Anschliessen" -Force | Out-Null

Write-Host "Aufgabe 'Mobilithek-Sicherung' eingerichtet (Pruefung alle 15 Minuten). Protokoll: logs\sicherung.log"
