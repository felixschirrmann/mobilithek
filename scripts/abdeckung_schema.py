"""Zahlen hinter den Spalten in db/SCHEMA.md, Abschnitt 3 (2_silver), aus den Silver-Daten neu berechnen.

    .venv\\Scripts\\python scripts\\abdeckung_schema.py          schreibt db/SCHEMA.md (nur wenn sich etwas ändert)
    .venv\\Scripts\\python scripts\\abdeckung_schema.py --probe  zeigt nur die Änderungen

Je Tabellenzeile mit ✅ wird gezählt, wie viele Angebote die genannten Spalten mindestens einmal füllen, und hinter
die Gesamtzahl der Angebote dieser Datenart geschrieben (z. B. "✅ 37/44"; Preise getrennt nach stat und dyn).
Zeilen ohne passende Silver-Spalte und die Ausnahmen in BEHALTEN bleiben unverändert. Liest nur, schreibt nie in db/.
Läuft einmal täglich aus scripts/sync_vm.py.
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from pathlib import Path

import duckdb

BASE = Path(__file__).resolve().parents[1]
SCHEMA = BASE / "db" / "SCHEMA.md"
SILVER = (BASE / "db" / "2_silver").as_posix()

QUELLEN = {
    "status_events": f"read_parquet('{SILVER}/status_events/*/*.parquet', union_by_name=true, hive_partitioning=true)",
    "preise": f"read_parquet('{SILVER}/preise/*.parquet', union_by_name=true)",
    "dim_standort": f"'{SILVER}/dim_standort.parquet'",
    "dim_station": f"'{SILVER}/dim_station.parquet'",
    "dim_ladepunkt": f"'{SILVER}/dim_ladepunkt.parquet'",
}
# vom Parser abgeleitet bzw. technisch: nicht "geliefert"
NICHT_ZAEHLEN = {"sub", "betreiber", "source_file", "fetched_utc", "datum", "hash", "quelle",
                 "gueltig_von", "gueltig_bis", "status_kategorie", "gueltig_ab"}
# in Silver nicht nachzählbar (Parser füllt last_updated mit publication_time) -> Text bleibt
BEHALTEN = {("status_events", "last_updated")}


def zaehlen(con) -> tuple[dict, dict]:
    """{tabelle: {spalte: anzahl}} (bei preise je 'spalte#stat'/'spalte#dyn') und Gesamtzahlen."""
    werte = {}
    for t, src in QUELLEN.items():
        spalten = [r[0] for r in con.sql(f"DESCRIBE SELECT * FROM {src}").fetchall() if r[0] not in NICHT_ZAEHLEN]
        teile = []
        for s in spalten:
            gefuellt = f"{s} IS NOT NULL AND trim({s}::VARCHAR) <> ''"
            if t == "preise":
                teile += [f"count(DISTINCT betreiber) FILTER ({gefuellt} AND quelle = '{q}') AS \"{s}#{q}\""
                          for q in ("stat", "dyn")]
            else:
                teile.append(f"count(DISTINCT betreiber) FILTER ({gefuellt}) AS \"{s}\"")
        rel = con.sql(f"SELECT {', '.join(teile)} FROM {src}")
        werte[t] = dict(zip(rel.columns, rel.fetchall()[0]))
    n_stat = con.sql(f"SELECT count(DISTINCT betreiber) FROM {QUELLEN['dim_ladepunkt']}").fetchall()[0][0]
    n_dyn = con.sql(f"SELECT count(DISTINCT betreiber) FROM {QUELLEN['status_events']}").fetchall()[0][0]
    return werte, {"stat": n_stat, "dyn": n_dyn}


def zelle(zahlen: list[int], gesamt: int) -> str:
    if len(set(zahlen)) == 1:
        return f"{zahlen[0]}/{gesamt}"
    if len(zahlen) == 2:
        return f"{zahlen[0]} / {zahlen[1]} von {gesamt}"
    return f"{min(zahlen)}–{max(zahlen)}/{gesamt}"


def neuer_text(t: str, spalten: list[str], werte: dict, n: dict) -> str | None:
    w = werte[t]
    if t == "preise":
        stat = [w.get(f"{s}#stat") for s in spalten]
        dyn = [w.get(f"{s}#dyn") for s in spalten]
        if None in stat:
            return None
        return f"✅ stat {zelle(stat, n['stat'])} · dyn {zelle(dyn, n['dyn'])}"
    zahlen = [w.get(s) for s in spalten]
    if None in zahlen:
        return None
    text = f"✅ {zelle(zahlen, n['dyn'] if t == 'status_events' else n['stat'])}"
    if t == "dim_standort" and spalten == ["nuts"]:
        text += f" (+{werte['dim_station']['nuts']}/{n['stat']} auf Säulenebene)"
    return text


def aktualisieren(md: str, werte: dict, n: dict, heute: dt.date) -> str:
    zeilen = md.split("\n")
    tabelle = None
    for i, z in enumerate(zeilen):
        if z.startswith("## "):
            tabelle = None
        m = re.match(r"### 3\.\d+ `(\w+)`", z)
        if m:
            tabelle = m.group(1) if m.group(1) in QUELLEN else None
            continue
        if tabelle is None or not z.startswith("|") or "✅" not in z:
            continue
        zellen = z.split("|")
        spalten = [s.strip().strip("`") for s in zellen[1].split(",")]
        if any((tabelle, s) in BEHALTEN for s in spalten):
            continue
        text = neuer_text(tabelle, spalten, werte, n)
        if text:
            zellen[-2] = f" {text} "
            zeilen[i] = "|".join(zellen)
    md = "\n".join(zeilen)
    return re.sub(r"Abschnitt 3: Stand [\d.]+, \d+ Angebote mit Stammdaten, \d+ mit dyn-Daten",
                  f"Abschnitt 3: Stand {heute.day}.{heute.month}.{heute.year}, {n['stat']} Angebote mit Stammdaten, "
                  f"{n['dyn']} mit dyn-Daten", md)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true", help="nichts schreiben, nur Änderungen zeigen")
    args = ap.parse_args()
    werte, n = zaehlen(duckdb.connect())
    alt = SCHEMA.read_text(encoding="utf-8")
    neu = aktualisieren(alt, werte, n, dt.date.today())
    geaendert = [(a, b) for a, b in zip(alt.split("\n"), neu.split("\n")) if a != b]
    for a, b in geaendert:
        print(f"- {a}\n+ {b}")
    if geaendert and not args.probe:
        SCHEMA.write_bytes(neu.encode("utf-8"))
    print(f"{len(geaendert)} Zeilen {'zu ändern' if args.probe else 'geändert'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
