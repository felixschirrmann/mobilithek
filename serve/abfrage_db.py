"""Abfrage-Datenbank db/mobilithek.duckdb anlegen: je Tabelle in db/3_gold und db/2_silver eine View, keine Daten.

    .venv\\Scripts\\python serve\\abfrage_db.py            nur neu anlegen, wenn Tabellen fehlen oder neu sind
    .venv\\Scripts\\python serve\\abfrage_db.py --neu      immer neu anlegen

Danach in jedem Werkzeug (DuckDB-Konsole, DBeaver, Python) einfach `FROM agg_tag_ladepunkt` schreiben.
Gold-Tabellen heißen wie ihre Dateien, Silver-Tabellen mit Vorsilbe `silver_` (z. B. `silver_status_events`;
`dim_ladepunkt` gibt es in beiden Schichten mit anderem Inhalt).
Die Views lesen die Parquet-Dateien bei jeder Abfrage, sind also immer auf dem Stand des letzten Syncs.
Die Datei enthält absolute Pfade und funktioniert nur zusammen mit db/2_silver und db/3_gold auf diesem Rechner.
Läuft nach jedem Sync aus scripts/sync_vm.py; schreibt nie in db/2_silver oder db/3_gold.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import duckdb

BASE = Path(__file__).resolve().parents[1]
GOLD = BASE / "db" / "3_gold"
SILVER = BASE / "db" / "2_silver"
ZIEL = BASE / "db" / "mobilithek.duckdb"
# älteres Speicherformat (lesbar ab DuckDB 0.10), damit auch Werkzeuge mit älterem DuckDB die Datei öffnen
# (z. B. SQLTools-Treiber von Evidence und Random Fractals, beide mit DuckDB 0.10.2)
SPEICHERFORMAT = "v1.0.0"

# frühere Namen (bis 30.11.2026) funktionieren weiter
ALT = {"abos": "dim_abo", "abruf_luecken": "fct_abruf_luecke", "ladepunkt_master": "dim_ladepunkt",
       "ladepunkt_zuordnung": "map_ladepunkt_zuordnung", "betreiber": "dim_betreiber",
       "status_intervalle": "fct_status_intervall", "ladevorgaenge": "fct_ladevorgang",
       "tag_ladepunkt": "agg_tag_ladepunkt", "monat_ladepunkt": "agg_monat_ladepunkt",
       "bestand_monat": "agg_bestand_monat", "preis_monat": "agg_preis_monat"}


def tabellen() -> dict[str, str]:
    """{name: glob} je Tabelle: einzelne Datei, Ordner mit Dateien oder mit Partitionen (z. B. datum=…/)."""
    t = {}
    for ordner, vorsilbe in ((GOLD, ""), (SILVER, "silver_")):
        if not ordner.is_dir():
            continue
        for p in sorted(ordner.iterdir()):
            if p.name.startswith(("_", ".")):
                continue
            if p.is_file() and p.suffix == ".parquet":
                t[vorsilbe + p.stem] = p.as_posix()
            elif p.is_dir() and any(p.glob("*/*.parquet")):
                t[vorsilbe + p.name] = f"{p.as_posix()}/*/*.parquet"
            elif p.is_dir() and any(p.glob("*.parquet")):
                t[vorsilbe + p.name] = f"{p.as_posix()}/*.parquet"
    return t


def vorhandene_views() -> set[str] | None:
    if not ZIEL.exists():
        return None
    try:
        with duckdb.connect(str(ZIEL), read_only=True) as con:
            form = con.sql("SELECT tags['storage_version'] FROM duckdb_databases() "
                           "WHERE database_name = current_database()").fetchall()[0][0] or ""
            if not form.startswith(SPEICHERFORMAT):
                return set()  # anderes Speicherformat -> neu anlegen
            return {r[0] for r in con.sql("SELECT view_name FROM duckdb_views() WHERE NOT internal").fetchall()}
    except duckdb.Error:  # z. B. gerade in DBeaver geöffnet
        return None


def anlegen(t: dict[str, str]) -> None:
    tmp = ZIEL.with_suffix(".duckdb.tmp")
    tmp.unlink(missing_ok=True)
    with duckdb.connect() as con:
        con.sql(f"ATTACH '{tmp.as_posix()}' AS ziel (STORAGE_VERSION '{SPEICHERFORMAT}')")
        con.sql("USE ziel")
        for name, pfad in t.items():
            con.sql(f"CREATE VIEW {name} AS SELECT * FROM read_parquet('{pfad}', union_by_name = true)")
        for alt, neu in ALT.items():
            if neu in t:
                con.sql(f"CREATE VIEW {alt} AS SELECT * FROM {neu}")
        con.sql("USE memory")
        con.sql("DETACH ziel")
    os.replace(tmp, ZIEL)  # schlägt fehl, solange ein Programm die Datei offen hat -> nächster Lauf


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--neu", action="store_true", help="immer neu anlegen")
    args = ap.parse_args()
    t = tabellen()
    if not t:
        print(f"keine Tabellen in {GOLD} oder {SILVER}")
        return 1
    soll = set(t) | {a for a, n in ALT.items() if n in t}
    ist = vorhandene_views()
    if not args.neu and ist == soll:
        print(f"{ZIEL.name} aktuell ({len(t)} Tabellen)")
        return 0
    if not args.neu and ist is None and ZIEL.exists():
        print(f"{ZIEL.name} gerade geöffnet, nicht geprüft")
        return 0
    try:
        anlegen(t)
    except (PermissionError, duckdb.Error) as e:
        print(f"{ZIEL.name} nicht geschrieben (Datei geöffnet?): {e}")
        return 1
    print(f"{ZIEL.name} angelegt: {', '.join(t)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
