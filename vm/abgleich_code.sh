#!/bin/bash
# Code auf der VM mit dem Stand in git (HEAD) vergleichen: etl/, vm/, config/ (nur versionierte Dateien).
# Zeilenenden (CRLF/LF) zählen nicht als Abweichung.
# Läuft auf dem Laptop (Git Bash), Ziel-VM aus config/vm_host.txt oder MOBILITHEK_VM.
#
#   bash vm/abgleich_code.sh              # nur vergleichen
#   bash vm/abgleich_code.sh --uebertragen  # abweichende Dateien aus HEAD auf die VM kopieren
#
# Danach: systemctl is-active für Parser-Timer, Aufräum-Timer und Sammler. Ein geänderter Sammler
# (etl/extract) wird erst nach "sudo systemctl restart mobilithek-sammler" wirksam; das macht das Skript nicht.
# Exit-Code 1: Abweichungen (ohne --uebertragen) oder ein Dienst läuft nicht.
set -uo pipefail
cd "$(dirname "$0")/.."
HOST=${MOBILITHEK_VM:-$(cat config/vm_host.txt 2>/dev/null | tr -d '\r\n')}
[ -n "$HOST" ] || { echo "Ziel-VM unbekannt: MOBILITHEK_VM setzen oder config/vm_host.txt anlegen"; exit 1; }
SSH=(ssh -i "$HOME/.ssh/oracle_mobilithek" -o BatchMode=yes -o ConnectTimeout=20 "$HOST")
PFADE=(etl vm config)
RESTLICH=mobilithek

git diff --quiet HEAD -- "${PFADE[@]}" || echo "Hinweis: lokal uncommittete Änderungen in ${PFADE[*]} - verglichen wird mit HEAD, nicht mit dem Arbeitsstand."

# Prüfsummen aus HEAD (ohne Zeilenende-Umwandlung) und von der VM
lokal=$(git ls-files -z -- "${PFADE[@]}" | while IFS= read -r -d '' f; do
    case "$f" in *.parquet) h=$(git show "HEAD:$f" | sha256sum | cut -d' ' -f1);;
                 *) h=$(git show "HEAD:$f" | tr -d '\r' | sha256sum | cut -d' ' -f1);; esac
    printf '%s  %s\n' "$h" "$f"; done | sort -k2)
REMOTE_SKRIPT='while IFS= read -r f; do
  if [ ! -f "$f" ]; then echo "FEHLT  $f"; continue; fi
  case "$f" in *.parquet) h=$(sha256sum < "$f");; *) h=$(tr -d "\r" < "$f" | sha256sum);; esac
  printf "%s  %s\n" "${h%% *}" "$f"; done'
entfernt=$(git ls-files -z -- "${PFADE[@]}" | tr '\0' '\n' | "${SSH[@]}" "cd $RESTLICH && $REMOTE_SKRIPT" | sort -k2) \
    || { echo "VM nicht erreichbar"; exit 1; }

abweichend=$(join -j2 -a1 -e FEHLT -o 0,1.1,2.1 <(echo "$lokal") <(echo "$entfernt") | awk '$2 != $3 {print $1}')
n=$(echo -n "$abweichend" | grep -c . || true)
if [ "$n" = 0 ]; then
    echo "Code auf der VM stimmt mit HEAD überein ($(echo "$lokal" | wc -l) Dateien)."
else
    echo "Abweichend oder fehlend auf der VM ($n):"; echo "$abweichend" | sed 's/^/  /'
    if [ "${1:-}" = "--uebertragen" ]; then
        echo "$abweichend" | tr '\n' '\0' | xargs -0 git archive --format=tar HEAD -- \
            | "${SSH[@]}" "cd $RESTLICH && tar -xf -" && echo "Übertragen ($n Dateien)." || { echo "Übertragen fehlgeschlagen"; exit 1; }
    fi
fi

echo "--- Dienste auf der VM"
rc=0
for u in mobilithek-parser.timer mobilithek-aufraeumen.timer mobilithek-sammler.service; do
    z=$("${SSH[@]}" "systemctl is-active $u" 2>/dev/null); [ "$z" = active ] || rc=1
    printf '  %-32s %s\n' "$u" "${z:-unbekannt}"
done
[ "$n" = 0 ] || [ "${1:-}" = "--uebertragen" ] || rc=1
exit $rc
