# Einmalig: Zertifikatspasswort aus Bitwarden holen und mit Windows DPAPI verschluesselt ablegen.
# Entschluesseln kann es nur dein Windows-Benutzer auf diesem Rechner.
# Ausfuehren im eigenen PowerShell-Fenster im Projektordner:
#   powershell -ExecutionPolicy Bypass -File scripts\setup_passwort.ps1
# Bei neuem Zertifikat/Passwort einfach erneut ausfuehren.

param(
    [string]$Eintrag = "Mobilithek"
)

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
$ziel = Join-Path $root "secrets\p12-password.dpapi"
New-Item -ItemType Directory -Force (Split-Path $ziel) | Out-Null

$hatCli = [bool](Get-Command bw -ErrorAction SilentlyContinue)
try {
    if ($hatCli) {
        $env:BW_SESSION = bw unlock --raw
        if (-not $env:BW_SESSION) { throw "Bitwarden konnte nicht entsperrt werden." }
        $klar = bw get password $Eintrag
        if (-not $klar) { throw "Kein Passwort fuer Eintrag '$Eintrag' gefunden." }
        $sec = ConvertTo-SecureString $klar -AsPlainText -Force
        Remove-Variable klar
    }
    else {
        $sec = Read-Host "Zertifikatspasswort (aus Bitwarden einfuegen)" -AsSecureString
    }
    # ohne -Key = DPAPI CurrentUser
    $sec | ConvertFrom-SecureString | Set-Content -Path $ziel -Encoding Ascii
}
finally {
    Remove-Item Env:BW_SESSION -ErrorAction SilentlyContinue
    if ($hatCli) { bw lock | Out-Null }
}

# Testen, ob das Zertifikat sich damit oeffnen laesst (ohne Abruf)
& .\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'etl/extract'); import collector as c; from cryptography.hazmat.primitives.serialization import pkcs12; cfg = c.load_config(); pkcs12.load_key_and_certificates((c.BASE / cfg['client']['certificate']).read_bytes(), c.load_password()); print('Passwort gespeichert, Zertifikat laesst sich oeffnen.')"
if ($LASTEXITCODE -ne 0) { Remove-Item $ziel; throw "Zertifikat liess sich nicht oeffnen - Passwort falsch? Datei wurde wieder entfernt." }
