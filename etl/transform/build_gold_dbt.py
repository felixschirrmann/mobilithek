"""Gold mit dbt: 2_silver -> 3_gold (Projekt etl/gold_dbt, Umbau von build_gold.py).

    python etl/transform/build_gold_dbt.py --gold DIR [--arbeit DATEI] [--silver DIR] [--abrufe DIR]

Ablauf: dbt baut alle Modelle in einer eigenen DuckDB-Datei (--arbeit) und testet sie. Nur wenn alles
bestanden ist, werden die Gold-Tabellen (Modelle mit meta.export) als Parquet geschrieben – je Datei erst
als *.tmp, dann umbenannt, damit Leser und Abgleich nie eine halbe Datei sehen.

Etappe 1: dim_abo, fct_abruf_luecke, dim_ladepunkt, map_ladepunkt_zuordnung, dim_betreiber.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import duckdb
import pyarrow.parquet as pq

BASE = Path(__file__).resolve().parents[2]
PROJEKT = BASE / "etl" / "gold_dbt"


def dbt(args: list[str], arbeit: Path) -> bool:
    from dbt.cli.main import dbtRunner
    ziel = arbeit.parent / "dbt_target"
    res = dbtRunner().invoke(args + ["--project-dir", str(PROJEKT), "--profiles-dir", str(PROJEKT),
                                     "--target-path", str(ziel), "--log-path", str(ziel / "logs")])
    return res.success


def exportieren(gold: Path, arbeit: Path, log=print) -> None:
    manifest = json.loads((arbeit.parent / "dbt_target" / "manifest.json").read_text(encoding="utf-8"))
    c = duckdb.connect(str(arbeit))  # gleiche Einstellungen wie die noch offene dbt-Verbindung
    c.execute("SET TimeZone = 'UTC'")
    for node in manifest["nodes"].values():
        meta = node.get("config", {}).get("meta", {})
        if node["resource_type"] != "model" or "export" not in meta:
            continue
        ziel = gold / meta["export"]
        ziel.parent.mkdir(parents=True, exist_ok=True)
        tmp = ziel.with_name(ziel.name + ".tmp")
        order = f" ORDER BY {meta['order_by']}" if meta.get("order_by") else ""
        c.execute(f'COPY (SELECT * FROM "{node["schema"]}"."{node["alias"]}"{order}) '
                  f"TO '{tmp.as_posix()}' (FORMAT parquet, COMPRESSION zstd)")
        os.replace(tmp, ziel)
        log(f"  {meta['export']}: {pq.ParquetFile(ziel).metadata.num_rows} Zeilen")
    c.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gold", type=Path, required=True, help="Zielordner der Gold-Tabellen")
    ap.add_argument("--arbeit", type=Path, help="DuckDB-Datei für Zwischenstände (Standard: db/_dbt/gold.duckdb)")
    ap.add_argument("--silver", type=Path, default=BASE / "db" / "2_silver")
    ap.add_argument("--abrufe", type=Path, default=BASE / "db" / "1_bronze" / "abrufe")
    ap.add_argument("--config", type=Path, default=BASE / "config" / "config.toml")
    ap.add_argument("--nur-bauen", action="store_true", help="bauen und testen, aber keine Parquet-Dateien schreiben")
    a = ap.parse_args()
    gold = a.gold.resolve()
    arbeit = (a.arbeit or BASE / "db" / "_dbt" / "gold.duckdb").resolve()
    # Der Laptop ist nur Spiegel der VM: dort nie in db/ schreiben
    if os.name == "nt" and (BASE / "db") in (gold, *gold.parents, *arbeit.parents):
        print("Auf Windows (Laptop-Spiegel) nicht in db/ schreiben: --gold und --arbeit außerhalb wählen.")
        return 2
    arbeit.parent.mkdir(parents=True, exist_ok=True)
    os.environ.update({
        "MOBILITHEK_DBT_DB": arbeit.as_posix(), "MOBILITHEK_GOLD": gold.as_posix(),
        "MOBILITHEK_SILVER": a.silver.resolve().as_posix(), "MOBILITHEK_ABRUFE": a.abrufe.resolve().as_posix(),
        "MOBILITHEK_CONFIG": a.config.resolve().as_posix(), "MOBILITHEK_REF": (BASE / "etl" / "ref").as_posix(),
    })
    t0 = time.monotonic()
    if not dbt(["build"], arbeit):
        print("dbt build fehlgeschlagen (Modell oder Test) – Gold bleibt unverändert.")
        return 1
    if not a.nur_bauen:
        print(f"Gold schreiben nach {gold}:")
        exportieren(gold, arbeit)
    print(f"fertig in {time.monotonic() - t0:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
