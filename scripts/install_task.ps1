# Richtet den Sammler als geplante Aufgabe ein: jede Minute ein Abruf, unsichtbar im Hintergrund.
# Voraussetzung: scripts\setup_passwort.ps1 wurde einmal ausgefuehrt.
# Ausfuehren:  powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1
# Pausieren:   Disable-ScheduledTask -TaskName "Mobilithek-Sammler"   (fortsetzen: Enable-ScheduledTask)
# Entfernen:   Unregister-ScheduledTask -TaskName "Mobilithek-Sammler" -Confirm:$false

$ErrorActionPreference = "Stop"
$root   = Split-Path $PSScriptRoot -Parent
$python = Join-Path $root ".venv\Scripts\pythonw.exe"
$script = Join-Path $root "etl\extract\collector.py"

if (-not (Test-Path (Join-Path $root "secrets\p12-password.dpapi"))) {
    throw "Passwort noch nicht eingerichtet. Zuerst scripts\setup_passwort.ps1 ausfuehren."
}

$action   = New-ScheduledTaskAction -Execute $python -Argument "`"$script`" --once" -WorkingDirectory $root
# Zeit-Trigger mit Wiederholung, laeuft auch nach Neustarts weiter (10 Jahre = praktisch unbegrenzt)
$trigger  = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
            -RepetitionInterval (New-TimeSpan -Minutes 1) -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 2)

Register-ScheduledTask -TaskName "Mobilithek-Sammler" -Action $action -Trigger $trigger `
    -Settings $settings -Description "Ruft Mobilithek-Abonnements ab (db\1_bronze)" -Force | Out-Null

Write-Host "Aufgabe 'Mobilithek-Sammler' eingerichtet, erster Lauf in ca. 1 Minute."
Write-Host "Kontrolle: powershell -ExecutionPolicy Bypass -File scripts\status.ps1"
