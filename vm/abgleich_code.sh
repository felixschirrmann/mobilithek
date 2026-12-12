#!/bin/bash
# Code auf der VM mit dem Stand in git (HEAD) vergleichen: etl/, vm/, config/ (nur versionierte Dateien).
# Verglichen wird bytegenau: Auch falsche Zeilenenden (CRLF) auf der VM sind eine Abweichung, sie brechen Shell-Skripte ab.
# Läuft auf dem Laptop (Git Bash), Ziel-VM aus config/vm_host.txt oder MOBILITHEK_VM.
#
#   bash vm/abgleich_code.sh              # nur vergleichen
#   bash vm/abgleich_code.sh --uebertragen  # abweichende Dateien aus HEAD auf die VM kopieren
#
# Übertragen wird nur nach zwei grünen Prüfungen, sonst bleibt die VM unverändert (Exit-Code 1):
#   1. Tests lokal (etl/tests/test_parser.py, test_gold.py --dbt). Dafür darf es in etl/, vm/, config/ keine
#      uncommitteten oder neuen Dateien geben: getestet wird der Arbeitsstand, übertragen HEAD.
#   2. Probelauf auf der VM (vm/probelauf.sh): dieselben Tests mit dem vollständigen HEAD in ~/mobilithek_probe
#      und der Python-Umgebung der VM; der Parser-Timer pausiert so lange, db/ bleibt unberührt.
# Python lokal: .venv des Repos, abweichend mit MOBILITHEK_PY.
#
# Geänderte systemd-Dateien (vm/mobilithek-*.service, *.timer) werden installiert (daemon-reload).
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

offen=$(git status --porcelain -- "${PFADE[@]}")
[ -z "$offen" ] || echo "Hinweis: lokal uncommittete Änderungen in ${PFADE[*]} - verglichen wird mit HEAD, nicht mit dem Arbeitsstand."

pruefen() {  # Tests lokal, dann Probelauf auf der VM; 0 = grün
    if [ -n "$offen" ]; then
        echo "Nicht übertragen: erst committen (getestet würde sonst ein anderer Stand als übertragen):"
        echo "$offen" | sed 's/^/  /'; return 1
    fi
    local py=${MOBILITHEK_PY:-}
    [ -n "$py" ] || for k in .venv/Scripts/python.exe .venv/bin/python; do [ -x "$k" ] && { py=$k; break; }; done
    [ -n "$py" ] || { echo "Nicht übertragen: keine Python-Umgebung (.venv oder MOBILITHEK_PY)"; return 1; }
    echo "--- Tests lokal"
    local t log
    for t in "test_parser.py" "test_gold.py --dbt"; do
        log=$(mktemp)
        # shellcheck disable=SC2086
        if PYTHONIOENCODING=utf-8 "$py" -X utf8 etl/tests/$t > "$log" 2>&1; then
            echo "  ok    $t"; rm -f "$log"
        else
            echo "  ROT   $t - Ausgabe:"; grep -v '^ok ' "$log" | tail -25 | sed 's/^/        /'; rm -f "$log"
            echo "Nicht übertragen: Tests lokal rot."; return 1
        fi
    done
    echo "--- Probelauf auf der VM (Parser-Timer pausiert)"
    git -c core.autocrlf=false archive --format=tar HEAD -- "${PFADE[@]}" \
        | "${SSH[@]}" "rm -rf ${RESTLICH}_probe && mkdir ${RESTLICH}_probe && tar -xf - -C ${RESTLICH}_probe && bash ${RESTLICH}_probe/vm/probelauf.sh" \
        || { echo "Nicht übertragen: Probelauf auf der VM rot oder nicht möglich."; return 1; }
}

# Prüfsummen aus HEAD und von der VM
lokal=$(git ls-files -z -- "${PFADE[@]}" | while IFS= read -r -d '' f; do
    h=$(git show "HEAD:$f" | sha256sum | cut -d' ' -f1)
    printf '%s  %s\n' "$h" "$f"; done | sort -k2)
REMOTE_SKRIPT='while IFS= read -r f; do
  if [ ! -f "$f" ]; then echo "FEHLT  $f"; continue; fi
  h=$(sha256sum < "$f")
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
        pruefen || exit 1
        echo "--- Übertragen"
        echo "$abweichend" | tr '\n' '\0' | xargs -0 git -c core.autocrlf=false archive --format=tar HEAD -- \
            | "${SSH[@]}" "cd $RESTLICH && tar -xf -" && echo "Übertragen ($n Dateien)." || { echo "Übertragen fehlgeschlagen"; exit 1; }
        # geänderte systemd-Dateien installieren (geänderte Exec-Zeilen wirken erst ab dem nächsten Start des Dienstes)
        units=$(echo "$abweichend" | grep -E '^vm/mobilithek-[^/]*\.(service|timer)$' | tr '\n' ' ')
        if [ -n "$units" ]; then
            "${SSH[@]}" "cd $RESTLICH && sudo install -m 644 $units /etc/systemd/system/ && sudo systemctl daemon-reload" \
                && echo "systemd-Dateien installiert: $units" || { echo "systemd-Dateien nicht installiert"; exit 1; }
        fi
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
