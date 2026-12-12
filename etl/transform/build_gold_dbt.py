"""Gold mit dbt: 2_silver -> 3_gold (Projekt etl/gold_dbt, Umbau von build_gold.py).

    python etl/transform/build_gold_dbt.py --gold DIR [--arbeit DATEI] [--silver DIR] [--abrufe DIR] [--rebuild]

Ablauf
  1. Dateiindex der Silver-Statusdateien (Abrufzeit min/max je Datei; nur neue Dateien werden gelesen) -> Stand
  2. dbt build für alle Modelle außer den tagesweisen (Stammdaten, Preise, Monatstabellen) samt Tests
  3. Tage bestimmen: die letzten --tage Tage, bei fehlenden Tagen ab dem ersten fehlenden, beim ersten Lauf
     oder --rebuild ab dem ersten Abostart
  4. dbt build der tagesweisen Modelle (tag:tagesweise) in Blöcken zu 7 Tagen, danach die Modelle, die deren
     Stand brauchen (tag:nach_tagesweise, z. B. dim_ladepunkt mit dem aktuellen Status; die Monatstabellen des
     Dashboards rechnen dabei den laufenden Monat und die Monate ab dem ersten neu gerechneten Tag neu)
  5. Nur wenn alles gebaut und getestet ist: Gold-Tabellen (Modelle mit meta.export) als Parquet schreiben –
     je Datei erst *.tmp, dann umbenannt, damit Leser und Abgleich nie eine halbe Datei sehen. Partitionierte
     Tabellen nur ab dem ersten Tag, der seit dem letzten erfolgreichen Export neu gerechnet wurde – oder
     früher, wenn im Zielordner eine Partition fehlt (gelöscht, neuer Zielordner).
  6. Doku (dbt docs als eine HTML-Datei) nach <gold>/_doku/gold_doku.html, höchstens einmal am Tag oder nach
     Änderungen am dbt-Projekt.

dbt läuft mit --quiet (nur Fehler); ausführliche dbt-Ausgabe mit Umgebungsvariable MOBILITHEK_DBT_LAUT=1.
Zwischenstände (auch die tagesweisen Tabellen über alle Tage) liegen in der DuckDB-Datei --arbeit;
daneben dbt_target/, status_dateien.parquet (Dateiindex) und export_offen.json.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

BASE = Path(__file__).resolve().parents[2]
PROJEKT = BASE / "etl" / "gold_dbt"
TAGE = 3     # so viele Tage werden je Lauf neu gerechnet (Betreiber melden teils Stunden zu spät)
BLOCK = 7    # Tage je dbt-Aufruf der tagesweisen Modelle (Neuaufbau)
NACHLAUF = 2  # ein Ladevorgang liest Intervalle bis 2 Tage nach seinem Beginn


def dbt(args: list[str], arbeit: Path, vars_: dict) -> bool:
    from dbt.cli.main import dbtRunner
    ziel = arbeit.parent / "dbt_target"
    leise = ["--quiet", "--no-use-colors"] if not os.environ.get("MOBILITHEK_DBT_LAUT") else []
    res = dbtRunner().invoke(leise + args + ["--vars", json.dumps(vars_), "--project-dir", str(PROJEKT),
                                     "--profiles-dir", str(PROJEKT), "--target-path", str(ziel),
                                     "--log-path", str(ziel / "logs")])
    return res.success


def verbinden(arbeit: Path) -> duckdb.DuckDBPyConnection:
    c = duckdb.connect(str(arbeit))  # gleiche Einstellungen wie die noch offene dbt-Verbindung
    c.execute("SET TimeZone = 'UTC'")
    return c


# ------------------------------------------------------------------ 1. Dateiindex
def dateiindex(silver: Path, index: Path) -> float | None:
    """Index (pfad, datum, fmin, fmax) aller status_events-Dateien schreiben; Fußzeilen nur für neue oder geänderte
    Dateien lesen. Ergebnis: Stand = größte Abrufzeit (epoch s) oder None ohne Dateien."""
    alt = {}
    if index.exists():
        t = pq.read_table(index).to_pylist()
        alt = {r["pfad"]: r for r in t}
    zeilen, neu = [], 0
    for f in (silver / "status_events").glob("datum=*/*.parquet"):
        st = f.stat()
        key = f.relative_to(silver).as_posix()
        r = alt.get(key)
        if r is None or (r["groesse"], r["mtime_ns"]) != (st.st_size, st.st_mtime_ns):
            md = pq.ParquetFile(f).metadata
            col = md.schema.names.index("fetched_utc")
            mins, maxs = [], []
            for i in range(md.num_row_groups):
                s = md.row_group(i).column(col).statistics
                if s is not None and s.has_min_max:
                    mins.append(s.min_raw / 1e6)  # Rohwert = Mikrosekunden UTC (ohne Zeitzonen-Paket)
                    maxs.append(s.max_raw / 1e6)
            r = {"pfad": key, "datum": f.parent.name[6:], "groesse": st.st_size, "mtime_ns": st.st_mtime_ns,
                 "fmin": min(mins, default=0.0), "fmax": max(maxs, default=0.0)}
            neu += 1
        zeilen.append(r)
    if neu or len(zeilen) != len(alt):
        schema = pa.schema([("pfad", pa.string()), ("datum", pa.string()), ("groesse", pa.int64()),
                            ("mtime_ns", pa.int64()), ("fmin", pa.float64()), ("fmax", pa.float64())])
        tmp = index.with_name(index.name + ".tmp")
        pq.write_table(pa.Table.from_pylist(zeilen, schema), tmp)
        os.replace(tmp, index)
    return max((r["fmax"] for r in zeilen), default=None)


# ------------------------------------------------------------------ 3. Tage
def tage_bestimmen(c, rebuild: bool, tage: int) -> list[date]:
    heute, erster = c.execute("""
        SELECT CAST(timezone('Europe/Berlin', (SELECT stand FROM main.stg_stand)) AS DATE),
               CAST(timezone('Europe/Berlin', min(abostart)) AS DATE) FROM main.int_abo""").fetchone()
    if erster is None:
        return []
    vorhanden = None
    if not rebuild and c.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'main' "
                                 "AND table_name = 'fct_status_intervall'").fetchone()[0]:
        vorhanden = c.execute("SELECT max(datum) FROM main.fct_status_intervall").fetchone()[0]
    start = heute - timedelta(days=tage - 1)
    if vorhanden:
        start = max(min(start, vorhanden + timedelta(days=1)), erster)
    else:
        start = erster
    return [start + timedelta(days=i) for i in range((heute - start).days + 1)]


def bloecke(tage: list[date]) -> list[dict]:
    """Blöcke zu BLOCK Tagen. Ladevorgänge/Tageswerte (av) laufen NACHLAUF Tage hinter den Intervallen (iv),
    damit jeder Ladevorgang die Intervalle seiner Folgetage schon vorfindet; der letzte Block holt auf."""
    out = []
    teile = [tage[i:i + BLOCK] for i in range(0, len(tage), BLOCK)]
    for k, b in enumerate(teile):
        av_von = b[0] - timedelta(days=NACHLAUF) if k else b[0]
        av_bis = b[-1] - timedelta(days=NACHLAUF) if k < len(teile) - 1 else b[-1]
        out.append({"iv_von": b[0].isoformat(), "iv_bis": b[-1].isoformat(),
                    "av_von": av_von.isoformat(), "av_bis": av_bis.isoformat()})
    return out


# ------------------------------------------------------------------ 5. Export
def export_modelle(arbeit: Path) -> list[tuple[str, dict]]:
    """(Relation, meta) aller Modelle mit meta.export aus dem letzten dbt-Manifest."""
    manifest = json.loads((arbeit.parent / "dbt_target" / "manifest.json").read_text(encoding="utf-8"))
    return [(f'"{n["schema"]}"."{n["alias"]}"', n["config"]["meta"]) for n in manifest["nodes"].values()
            if n["resource_type"] == "model" and "export" in n.get("config", {}).get("meta", {})]


def erste_fehlende_partition(gold: Path, arbeit: Path) -> date | None:
    """Erster Tag, dessen Partition in der Arbeits-DB steht, im Zielordner aber fehlt (gelöscht oder neuer
    Zielordner) – ab dort wird mit exportiert."""
    c = verbinden(arbeit)
    erste = None
    for rel, meta in export_modelle(arbeit):
        sp = meta.get("partition")
        if not sp:
            continue
        try:
            werte = [r[0] for r in c.execute(f"SELECT DISTINCT {sp} FROM {rel}").fetchall()]
        except duckdb.CatalogException:  # Tabelle noch nicht gebaut
            continue
        for w in werte:
            txt = w.isoformat() if sp == "datum" else w
            if not (gold / meta["export"] / f"{sp}={txt}" / "data.parquet").exists():
                tag = w if sp == "datum" else date.fromisoformat(w + "-01")
                erste = min(erste or tag, tag)
    c.close()
    return erste


def exportieren(gold: Path, arbeit: Path, offen_ab: date | None, bis: date | None, log=print) -> None:
    c = verbinden(arbeit)
    for rel, meta in export_modelle(arbeit):
        order = f" ORDER BY {meta['order_by']}" if meta.get("order_by") else ""
        if not meta.get("partition"):
            ziel = gold / meta["export"]
            try:
                c.execute(f"SELECT 1 FROM {rel} LIMIT 0")
            except duckdb.CatalogException:  # nicht gebaut (z. B. noch kein Abo mit Daten)
                log(f"  {meta['export']}: nicht gebaut")
                continue
            n = schreiben(c, f"SELECT * FROM {rel}{order}", ziel)
            log(f"  {meta['export']}: {n} Zeilen")
            continue
        if offen_ab is None or bis is None:
            continue
        sp = meta["partition"]
        if sp == "datum":
            von = max(offen_ab, c.execute(f"SELECT min(datum) FROM {rel}").fetchone()[0] or offen_ab)
            werte = [(von + timedelta(days=i)).isoformat() for i in range((bis - von).days + 1)]
        else:  # monat
            werte = sorted({(offen_ab + timedelta(days=i)).strftime("%Y-%m") for i in range((bis - offen_ab).days + 1)})
            vorh = {r[0] for r in c.execute(f"SELECT DISTINCT monat FROM {rel}").fetchall()}
            werte = [w for w in werte if w in vorh]
        n = 0
        for w in werte:
            lit = f"DATE '{w}'" if sp == "datum" else f"'{w}'"
            n += schreiben(c, f"SELECT * FROM {rel} WHERE {sp} = {lit}{order}",
                           gold / meta["export"] / f"{sp}={w}" / "data.parquet")
        log(f"  {meta['export']}: {len(werte)} Partitionen ({werte[0]}..{werte[-1]}), {n} Zeilen" if werte
            else f"  {meta['export']}: keine Partition")
    c.close()


def schreiben(c, query: str, ziel: Path) -> int:
    ziel.parent.mkdir(parents=True, exist_ok=True)
    tmp = ziel.with_name(ziel.name + ".tmp")
    c.execute(f"COPY ({query}) TO '{tmp.as_posix()}' (FORMAT parquet, COMPRESSION zstd)")
    os.replace(tmp, ziel)
    return pq.ParquetFile(ziel).metadata.num_rows


# ------------------------------------------------------------------ 6. Doku
def doku(gold: Path, arbeit: Path, vars_: dict) -> None:
    """dbt docs als eine HTML-Datei nach <gold>/_doku/gold_doku.html – nur wenn sie fehlt, älter als ein Tag
    ist oder das dbt-Projekt neuer ist (Beschreibungen geändert)."""
    ziel = gold / "_doku" / "gold_doku.html"
    projekt = max(p.stat().st_mtime for p in PROJEKT.rglob("*") if p.is_file())
    if ziel.exists() and ziel.stat().st_mtime > max(projekt, time.time() - 86400):
        return
    if not dbt(["docs", "generate", "--static"], arbeit, vars_):
        print("dbt docs fehlgeschlagen (Gold ist trotzdem geschrieben)")
        return
    ziel.parent.mkdir(parents=True, exist_ok=True)
    tmp = ziel.with_name(ziel.name + ".tmp")
    tmp.write_bytes((arbeit.parent / "dbt_target" / "static_index.html").read_bytes())
    os.replace(tmp, ziel)
    print(f"  Doku: {ziel}")


# ------------------------------------------------------------------ Ablauf
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gold", type=Path, required=True, help="Zielordner der Gold-Tabellen")
    ap.add_argument("--arbeit", type=Path, help="DuckDB-Datei für Zwischenstände (Standard: db/_dbt/gold.duckdb)")
    ap.add_argument("--silver", type=Path, default=BASE / "db" / "2_silver")
    ap.add_argument("--abrufe", type=Path, default=BASE / "db" / "1_bronze" / "abrufe")
    ap.add_argument("--config", type=Path, default=BASE / "config" / "config.toml")
    ap.add_argument("--ref", type=Path, default=BASE / "etl" / "ref", help="Referenzdaten (NUTS, Betreiber-Korrekturen)")
    ap.add_argument("--rebuild", action="store_true", help="tagesweise Tabellen ab dem ersten Abostart neu")
    ap.add_argument("--tage", type=int, default=TAGE, help="so viele Tage neu rechnen (Standard 3)")
    ap.add_argument("--nur-bauen", action="store_true", help="bauen und testen, aber keine Parquet-Dateien schreiben")
    a = ap.parse_args()
    gold = a.gold.resolve()
    arbeit = (a.arbeit or BASE / "db" / "_dbt" / "gold.duckdb").resolve()
    # Der Laptop ist nur Spiegel der VM: dort nie in db/ schreiben
    if os.name == "nt" and (BASE / "db") in (gold, *gold.parents, *arbeit.parents):
        print("Auf Windows (Laptop-Spiegel) nicht in db/ schreiben: --gold und --arbeit außerhalb wählen.")
        return 2
    arbeit.parent.mkdir(parents=True, exist_ok=True)
    silver = a.silver.resolve()
    index = arbeit.parent / "status_dateien.parquet"
    os.environ.update({
        "MOBILITHEK_DBT_DB": arbeit.as_posix(), "MOBILITHEK_GOLD": gold.as_posix(),
        "MOBILITHEK_SILVER": silver.as_posix(), "MOBILITHEK_ABRUFE": a.abrufe.resolve().as_posix(),
        "MOBILITHEK_CONFIG": a.config.resolve().as_posix(), "MOBILITHEK_REF": a.ref.resolve().as_posix(),
        "MOBILITHEK_DATEIEN": index.as_posix(),
    })
    t0 = time.monotonic()
    stand = dateiindex(silver, index)
    if stand is None:
        print("keine status_events")
        return 1
    stand_txt = datetime.fromtimestamp(stand, timezone.utc).isoformat()
    vars_ = {"stand": stand_txt}

    if not dbt(["build", "--exclude", "tag:tagesweise", "tag:nach_tagesweise"], arbeit, vars_):
        print("dbt build fehlgeschlagen (Modell oder Test) – Gold bleibt unverändert.")
        return 1

    c = verbinden(arbeit)
    tage = tage_bestimmen(c, a.rebuild, a.tage)
    c.close()
    offen_datei = arbeit.parent / "export_offen.json"
    offen = json.loads(offen_datei.read_text(encoding="utf-8")) if offen_datei.exists() else {}
    offen_ab = date.fromisoformat(offen["ab"]) if offen.get("ab") else None
    if tage:
        offen_ab = min(offen_ab or tage[0], tage[0])
        offen_datei.write_text(json.dumps({"ab": offen_ab.isoformat()}), encoding="utf-8")
        for k, b in enumerate(bloecke(tage)):
            nur_iv = b["av_bis"] < b["av_von"]  # Block kürzer als der Nachlauf: nur Intervalle
            print(f"tagesweise: Intervalle {b['iv_von']}..{b['iv_bis']}, Ladevorgänge/Tage "
                  + ("folgen" if nur_iv else f"{b['av_von']}..{b['av_bis']}"))
            auswahl = "fct_status_intervall" if nur_iv else "tag:tagesweise"
            args = ["build", "--select", auswahl] + (["--full-refresh"] if a.rebuild and k == 0 else [])
            if not dbt(args, arbeit, {**vars_, **b}):
                print("dbt build fehlgeschlagen (Modell oder Test) – Gold bleibt unverändert.")
                return 1
        # Modelle, die den Stand der tagesweisen Tabellen brauchen (dim_ladepunkt: aktueller Status); neu_von: ab
        # diesem Tag sind die Tageswerte neu, die Monatstabellen des Dashboards rechnen diese Monate neu
        if not dbt(["build", "--select", "tag:nach_tagesweise"], arbeit, {**vars_, "neu_von": tage[0].isoformat()}):
            print("dbt build fehlgeschlagen (Modell oder Test) – Gold bleibt unverändert.")
            return 1
    else:
        print("noch kein Abo mit Daten – keine tagesweisen Tabellen")

    if not a.nur_bauen:
        fehlt = erste_fehlende_partition(gold, arbeit)
        if fehlt and (offen_ab is None or fehlt < offen_ab):
            print(f"im Zielordner fehlen Partitionen ab {fehlt} – werden mitgeschrieben")
            offen_ab = fehlt
        print(f"Gold schreiben nach {gold} (Stand {stand_txt}):")
        exportieren(gold, arbeit, offen_ab, tage[-1] if tage else None)
        offen_datei.unlink(missing_ok=True)
        doku(gold, arbeit, {**vars_, **(bloecke(tage)[-1] if tage else {})})  # Tagesmodelle brauchen Blockvariablen
    print(f"fertig in {time.monotonic() - t0:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
