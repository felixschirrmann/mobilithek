# Zeigt, ob der Sammler laeuft und wie es um jedes Abo steht.
#   powershell -ExecutionPolicy Bypass -File scripts\status.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\status.ps1 -NurProbleme   (nur Abos mit Fehler/ohne Daten)

param([switch]$NurProbleme)

Set-Location (Split-Path $PSScriptRoot -Parent)
$bronze = "db\1_bronze"

$t = Get-ScheduledTask -TaskName "Mobilithek-Sammler" -ErrorAction SilentlyContinue
if (-not $t) { Write-Host "Geplante Aufgabe ist nicht eingerichtet (scripts\install_task.ps1)." }
else {
    $i = $t | Get-ScheduledTaskInfo
    Write-Host ("Aufgabe: {0}, letzter Lauf {1}, Ergebnis {2}, naechster Lauf {3}" -f `
        $t.State, $i.LastRunTime, $i.LastTaskResult, $i.NextRunTime)
}

# Abos laut Konfiguration
$abos = @()
$cur = $null
foreach ($line in Get-Content config\config.toml) {
    if ($line -match '^\s*\[\[subscription\]\]') { if ($cur) { $abos += $cur }; $cur = @{} }
    elseif ($cur -and $line -match '^\s*(name|kind)\s*=\s*"([^"]*)"') { $cur[$Matches[1]] = $Matches[2] }
    elseif ($cur -and $line -match '^\s*enabled\s*=\s*(true|false)') { $cur['enabled'] = ($Matches[1] -eq 'true') }
}
if ($cur) { $abos += $cur }

$heute = (Get-Date).ToUniversalTime().ToString("yyyy\\MM\\dd")
$jetzt = (Get-Date).ToUniversalTime()
$zeilen = foreach ($a in $abos) {
    $st = Join-Path "$bronze\_state" "$($a.name).json"
    $s = if (Test-Path $st) { Get-Content $st -Raw | ConvertFrom-Json } else { $null }
    $dir = Join-Path "$bronze\pakete\$($a.name)" $heute
    $pakete = if (Test-Path $dir) { (Get-ChildItem $dir -Filter *.json.gz).Count } else { 0 }
    $letzteDaten = if ($s -and $s.last_data_utc) { [datetime]::Parse($s.last_data_utc).ToLocalTime() } else { $null }
    $alterMin = if ($s -and $s.last_poll_utc) { [int]($jetzt - [datetime]::Parse($s.last_poll_utc).ToUniversalTime()).TotalMinutes } else { $null }
    $http = if ($s) { $s.last_http } else { "-" }
    $hinweis = if ($a.ContainsKey('enabled') -and -not $a.enabled) { "deaktiviert" }
               elseif (-not $s) { "noch nie abgerufen" }
               elseif ($http -notin 200, 204, 304) { "FEHLER" }
               elseif ($alterMin -gt 5) { "seit $alterMin min nicht abgerufen" }
               elseif (-not $letzteDaten) { "noch keine Daten" }
               else { "" }
    [pscustomobject]@{
        Abo = $a.name; Art = $a.kind; HTTP = $http
        "Pakete heute" = $pakete
        "letzte Daten" = if ($letzteDaten) { $letzteDaten.ToString("dd.MM. HH:mm") } else { "-" }
        Hinweis = $hinweis
    }
}
if ($NurProbleme) { $zeilen = $zeilen | Where-Object { $_.Hinweis -and $_.Hinweis -ne 'deaktiviert' } }
Write-Host ("`n{0} Abos ({3} deaktiviert), davon {1} mit Daten, {2} mit Fehler" -f $abos.Count,
    ($zeilen | Where-Object { $_.'letzte Daten' -ne '-' }).Count, ($zeilen | Where-Object Hinweis -eq 'FEHLER').Count, ($abos | Where-Object { $_.ContainsKey('enabled') -and -not $_.enabled }).Count)
$zeilen | Sort-Object Abo | Format-Table -AutoSize

if (Test-Path logs\collector.log) {
    Write-Host "Letzte Meldungen aus logs\collector.log:"
    Get-Content logs\collector.log -Tail 5
}
