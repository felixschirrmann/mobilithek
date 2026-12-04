"""Dashboard-Views rechnen und als Tabellen in db/dashboard.duckdb ablegen.

    .venv\\Scripts\\python dashboard\\export_views.py

Liest jede Datei dashboard/aufbau/v_*.sql, setzt den Pfad zu db/3_gold ein und speichert das Ergebnis als
Tabelle gleichen Namens. Geschrieben wird erst in eine temporäre Datei, die danach die alte ersetzt; Leser
(Dashboard) sehen so nie einen halben Stand. Gedacht für den Lauf nach jedem Gold-Lauf.
"""
from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path

import duckdb

BASE = Path(__file__).resolve().parents[1]
GOLD = BASE / "db" / "3_gold"
AUFBAU = BASE / "dashboard" / "aufbau"
ZIEL = BASE / "db" / "dashboard.duckdb"
# älteres Speicherformat, damit auch Werkzeuge mit älterem DuckDB die Datei öffnen
SPEICHERFORMAT = "v1.0.0"


def main() -> int:
    dateien = sorted(AUFBAU.glob("v_*.sql"))
    if not dateien:
        print(f"keine Views in {AUFBAU}", file=sys.stderr)
        return 1
    tmp = ZIEL.with_suffix(".duckdb.tmp")
    tmp.unlink(missing_ok=True)
    with duckdb.connect() as con:
        con.execute(f"ATTACH '{tmp.as_posix()}' AS ziel (STORAGE_VERSION '{SPEICHERFORMAT}')")
        for datei in dateien:
            name = datei.stem
            sql = datei.read_text(encoding="utf-8").replace("__GOLD__", GOLD.as_posix())
            # CREATE ... VIEW <name> AS <abfrage>: nur die Abfrage verwenden
            abfrage = re.split(r"CREATE\s+(?:OR\s+REPLACE\s+)?VIEW\s+\w+\s+AS", sql, maxsplit=1, flags=re.I)[-1]
            abfrage = abfrage.strip().rstrip(";")
            t0 = time.time()
            con.execute(f"CREATE TABLE ziel.{name} AS {abfrage}")
            n = con.execute(f"SELECT count(*) FROM ziel.{name}").fetchone()[0]
            print(f"{name}: {n} Zeilen, {time.time() - t0:.1f} s")
        con.execute("DETACH ziel")
    os.replace(tmp, ZIEL)
    print(f"geschrieben: {ZIEL}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
