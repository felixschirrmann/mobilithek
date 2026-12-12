#!/bin/bash
# Einrichtung auf der Oracle-VM (Ubuntu 24.04). Aufruf im Projektordner: bash vm/install.sh
set -euo pipefail
cd "$(dirname "$0")/.."

sudo apt-get update -q
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -q python3-venv unattended-upgrades

python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r vm/requirements.txt

mkdir -p secrets logs
chmod 700 secrets

sudo install -m 644 vm/mobilithek-sammler.service vm/mobilithek-parser.service vm/mobilithek-parser.timer \
  vm/mobilithek-aufraeumen.service vm/mobilithek-aufraeumen.timer "vm/mobilithek-meldung@.service" \
  /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable mobilithek-sammler
sudo systemctl enable --now mobilithek-parser.timer      # Parser alle 15 Minuten
sudo systemctl enable --now mobilithek-aufraeumen.timer  # täglich: Tagesarchive packen, Rohdaten aufräumen
echo "Installation fertig. Es fehlen noch Zertifikat (secrets/certificate.p12) und Passwort (vm/setup_passwort.sh)."
