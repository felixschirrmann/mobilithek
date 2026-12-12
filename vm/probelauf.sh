#!/bin/bash
# Probelauf auf der VM vor dem Einspielen neuen Codes: die Tests (etl/tests) aus einem Probeordner mit der
# Python-Umgebung der VM. Sie arbeiten auf künstlichen Daten in einem Temp-Ordner; db/ bleibt unberührt.
#
#   bash ~/mobilithek_probe/vm/probelauf.sh     # ruft vm/abgleich_code.sh --uebertragen auf
#
# Speicher: Gold-Lauf und Tests sollen nicht gleichzeitig laufen. Deshalb wird der Parser-Timer für die Dauer
# angehalten und ein laufender Parser abgewartet (höchstens 30 min, sonst Abbruch). Der Timer läuft danach in
# jedem Fall wieder an (Persistent=true holt einen verpassten Lauf sofort nach).
# Exit-Code 0: Tests grün. Sonst: nicht einspielen.
set -uo pipefail
PROBE=$(cd "$(dirname "$0")/.." && pwd)
PY=$HOME/mobilithek/.venv/bin/python
cd "$PROBE"

sudo systemctl stop mobilithek-parser.timer || exit 1
trap 'sudo systemctl start mobilithek-parser.timer' EXIT
for _ in $(seq 180); do
    z=$(systemctl is-active mobilithek-parser.service)
    [ "$z" = active ] || [ "$z" = activating ] || break
    sleep 10
done
[ "$z" = active ] || [ "$z" = activating ] && { echo "Parser läuft seit über 30 min - Probelauf abgebrochen"; exit 1; }

rc=0
for t in "test_parser.py" "test_gold.py --dbt"; do
    # shellcheck disable=SC2086
    if nice -n 10 "$PY" -X utf8 etl/tests/$t > "/tmp/probelauf_${t%%.*}.log" 2>&1; then
        echo "  ok    $t (VM)"
    else
        echo "  ROT   $t (VM) - Ausgabe:"; grep -v '^ok ' "/tmp/probelauf_${t%%.*}.log" | tail -25 | sed 's/^/        /'
        rc=1
    fi
done
exit $rc
