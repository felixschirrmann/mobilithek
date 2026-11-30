#!/bin/bash
# Zertifikatspasswort auf der VM hinterlegen. Nur vom Nutzer selbst auszuführen:
#   bash ~/mobilithek/vm/setup_passwort.sh
# Das Passwort wird mit systemd-creds verschlüsselt (Schlüssel dieser VM) und nur dem Dienst übergeben.
set -euo pipefail
DIR=/home/ubuntu/mobilithek
CRED=/etc/credstore.encrypted/p12-password

[ -f "$DIR/secrets/certificate.p12" ] || { echo "Zertifikat fehlt: $DIR/secrets/certificate.p12"; exit 1; }

IFS= read -rsp "Zertifikatspasswort (Eingabe bleibt unsichtbar): " PW; echo
sudo install -d -m 700 /etc/credstore.encrypted
printf '%s' "$PW" | sudo systemd-creds encrypt --name=p12-password - "$CRED"
unset PW
sudo chmod 600 "$CRED"

echo "Prüfe, ob sich das Zertifikat öffnen lässt ..."
sudo systemd-run --quiet --wait --pipe --collect \
  -p User=ubuntu -p WorkingDirectory="$DIR" \
  -p LoadCredentialEncrypted=p12-password:"$CRED" \
  "$DIR/.venv/bin/python" -c "import sys; sys.path.insert(0, 'etl/extract'); import collector as c; \
c.build_ssl_context(c.BASE / c.load_config()['client']['certificate'], c.load_password()); print('Zertifikat OK')"
echo "Fertig. Dienst starten mit: sudo systemctl start mobilithek-sammler"
