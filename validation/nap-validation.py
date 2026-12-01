"""Füllgrad je Spalte für alle Silver- und Gold-Tabellen (leer = NULL oder leerer Text).

Aufruf (aus beliebigem Ordner):
    python -X utf8 validation/nap-validation.py [ergebnis.json]

Gibt je Tabelle eine Zusammenfassung aus und danach alle lückenhaften Spalten,
aufsteigend nach Füllgrad. Mit Dateiname wird zusätzlich das Ergebnis als JSON gespeichert.
"""
import json
import os
import sys
from pathlib import Path

import duckdb

os.chdir(Path(__file__).resolve().parent.parent)

T = {
    "silver.dim_standort": ("db/2_silver/dim_standort.parquet", "gueltig_bis IS NULL"),
    "silver.dim_station": ("db/2_silver/dim_station.parquet", "gueltig_bis IS NULL"),
    "silver.dim_ladepunkt": ("db/2_silver/dim_ladepunkt.parquet", "gueltig_bis IS NULL"),
    "silver.status_events": ("db/2_silver/status_events/*/*.parquet", "true"),
    "silver.preise": ("db/2_silver/preise/*.parquet", "true"),
}
for n in ["dim_ladepunkt", "dim_betreiber", "dim_abo", "map_ladepunkt_zuordnung", "fct_abruf_luecke",
          "agg_bestand_monat", "agg_preis_monat"]:
    T["gold." + n] = (f"db/3_gold/{n}.parquet", "true")
for n in ["fct_ladevorgang", "fct_status_intervall", "agg_tag_ladepunkt", "agg_monat_ladepunkt"]:
    T["gold." + n] = (f"db/3_gold/{n}/*/*.parquet", "true")

c = duckdb.connect()
out = {}
for name, (pfad, wo) in T.items():
    src = f"(SELECT * FROM read_parquet('{pfad}', union_by_name = true) WHERE {wo})"
    cols = [r[0] for r in c.execute(f"DESCRIBE SELECT * FROM {src}").fetchall()]
    exprs = ", ".join(f"count(nullif(trim(CAST(\"{k}\" AS VARCHAR)), ''))" for k in cols)
    row = c.execute(f"SELECT count(*), {exprs} FROM {src}").fetchall()[0]
    n = row[0]
    out[name] = {"zeilen": n, "filter": wo,
                 "spalten": {k: (round(100 * v / n, 1) if n else None) for k, v in zip(cols, row[1:])}}

if len(sys.argv) > 1:
    json.dump(out, open(sys.argv[1], "w", encoding="utf-8"), ensure_ascii=False, indent=1)

print("Tabelle                              Zeilen  Spalten  Ø Füllung  voll")
for name, t in out.items():
    werte = [v for v in t["spalten"].values() if v is not None]
    voll = sum(v >= 99.95 for v in werte)
    schnitt = f"{sum(werte) / len(werte):5.1f} %" if werte else "    –  "
    print(f"{name:34} {t['zeilen']:>9}  {len(t['spalten']):>7}  {schnitt:>9}  {voll:>4}")

print("\nLückenhafte Spalten, aufsteigend nach Füllgrad:")
luecken = [(v, name, k) for name, t in out.items() for k, v in t["spalten"].items() if v is not None and v < 99.95]
for v, name, k in sorted(luecken):
    print(f"{v:6.1f} %  {name:34} {k}")
