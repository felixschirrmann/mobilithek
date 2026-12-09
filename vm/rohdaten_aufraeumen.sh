#!/bin/bash
# Rohdaten auf der VM begrenzen. Läuft täglich nach vm/tagesarchiv.py (mobilithek-aufraeumen.service).
#
#   1. Lose Pakete (db/1_bronze/pakete/<abo>/<JJJJ>/<MM>/<TT>) älter als LOSE_TAGE Tage löschen,
#      wenn das Tagesarchiv (db/1_bronze/archiv) dafür existiert.
#   2. Tagesarchive älter als TAGE Tage löschen, wenn der Laptop sie schon abgeglichen hat.
#   3. Lose Pakete ohne Archiv (falls das Packen einmal fehlschlug) älter als TAGE Tage löschen,
#      ebenfalls nur, wenn der Laptop sie schon abgeglichen hat.
#
#   bash vm/rohdaten_aufraeumen.sh
#   PROBE=1 bash vm/rohdaten_aufraeumen.sh    # nur zählen, nichts löschen
#
# Alle Regeln löschen außerdem nur, was der Parser schon gelesen hat: Maßstab ist die jüngste Änderung der
# Tabellen in db/3_gold (jeder erfolgreiche Parser-Lauf schreibt sie neu), abzüglich eines Tages Sicherheit.
# Steht der Parser (Gold älter als 3 Tage minus Sicherheit), bleibt entsprechend alles liegen; fehlt Gold, wird nichts gelöscht.
#
# "Abgeglichen": scripts/sync_vm.py setzt nach jedem erfolgreichen Abgleich die Marke
# db/1_bronze/_state/laptop_abgleich_ok auf den Zeitpunkt, zu dem es die Dateiliste gelesen hat.
# Regeln 2 und 3 löschen nur, was mindestens einen Tag vor dieser Marke entstanden ist.
set -euo pipefail
cd "$(dirname "$0")/.."
TAGE=${TAGE:-90}
LOSE_TAGE=${LOSE_TAGE:-3}
PROBE=${PROBE:-0}
MARKE=db/1_bronze/_state/laptop_abgleich_ok
PAKETE=db/1_bronze/pakete
ARCHIV=db/1_bronze/archiv
GOLD=db/3_gold
gold_ts=$(find "$GOLD" -maxdepth 1 -type f -name '*.parquet' -printf '%T@
' 2>/dev/null | sort -n | tail -1 | cut -d. -f1)
if [ -z "$gold_ts" ]; then
    echo "=== $(date -u +%Y-%m-%dT%H:%M:%SZ) Aufräumen abgebrochen: keine Tabellen in $GOLD, Lesestand des Parsers unbekannt - nichts gelöscht"
    exit 0
fi
gelesen=$((gold_ts - 86400))              # Pakete, die vor diesem Zeitpunkt entstanden sind, hat der Parser gelesen
gelesen_tag=$(date -u -d "@$gelesen" +%Y%m%d)
weg() { if [ "$PROBE" = 1 ]; then :; else rm -rf -- "$@"; fi; }

echo "=== $(date -u +%Y-%m-%dT%H:%M:%SZ) Aufräumen (Parser-Stand: $(date -u -d "@$gold_ts" +%Y-%m-%dT%H:%MZ)): lose Pakete > $LOSE_TAGE Tage (mit Archiv), Rohdaten > $TAGE Tage$([ "$PROBE" = 1 ] && echo ' (nur Probe)')"

# 1. lose Tagesordner mit Archiv
grenze_lose=$(date -u -d "-$LOSE_TAGE days" +%Y%m%d)
n=0; ungelesen=0
for tag in $(find "$PAKETE" -mindepth 4 -maxdepth 4 -type d 2>/dev/null); do
    IFS=/ read -r _ _ _ abo y m d <<< "$tag"
    [[ "$y$m$d" < "$grenze_lose" ]] || continue
    [[ "$y$m$d" < "$gelesen_tag" ]] || { ungelesen=$((ungelesen + 1)); continue; }
    [ -f "$ARCHIV/$abo/$y/${abo}_$y$m$d.tar" ] || continue
    weg "$tag"; n=$((n + 1))
done
echo "1. lose Tagesordner mit Archiv gelöscht: $n (vom Parser noch nicht gelesen, behalten: $ungelesen)"

# 2./3. nur bis zur Marke des Laptops
if [ ! -f "$MARKE" ]; then
    echo "2./3. kein erfolgreicher Laptop-Abgleich bekannt ($MARKE fehlt) - nichts weiter gelöscht"
else
    alter=$(date -d "-$TAGE days" +%s)
    abgleich=$(( $(stat -c %Y "$MARKE") - 86400 ))
    grenze=$(( alter < abgleich ? alter : abgleich ))
    grenze=$(( grenze < gelesen ? grenze : gelesen ))
    echo "   Grenze: $(date -u -d "@$grenze" +%Y-%m-%dT%H:%MZ) (letzter Laptop-Abgleich: $(date -u -r "$MARKE" +%Y-%m-%dT%H:%MZ))"
    a=$(find "$ARCHIV" -type f -name '*.tar' ! -newermt "@$grenze" 2>/dev/null | wc -l)
    [ "$PROBE" = 1 ] || find "$ARCHIV" -type f -name '*.tar' ! -newermt "@$grenze" -delete 2>/dev/null || true
    echo "2. Tagesarchive gelöscht: $a"
    l=$(find "$PAKETE" -type f ! -newermt "@$grenze" 2>/dev/null | wc -l)
    [ "$PROBE" = 1 ] || find "$PAKETE" -type f ! -newermt "@$grenze" -delete 2>/dev/null || true
    echo "3. lose Pakete ohne Archiv gelöscht: $l"
fi
[ "$PROBE" = 1 ] || find "$PAKETE" "$ARCHIV" -mindepth 1 -type d -empty -delete 2>/dev/null || true
echo "   frei: $(df -h --output=avail / | tail -1 | tr -d ' ')"
