"""Zwei Gold-Stände vergleichen (z. B. build_gold.py gegen build_gold_dbt.py).

    python -X utf8 validation/vergleich_gold.py ALT_DIR NEU_DIR [tabelle ...]

Je Tabelle: Spalten (fehlend/zusätzlich/andere Typen), Zeilenzahl, Zeilen nur in ALT bzw. nur in NEU
(Vergleich über die gemeinsamen Spalten, Reihenfolge egal) und je Spalte die Zahl abweichender Werte.
Liest nur; schreibt nichts.
"""
import sys
from pathlib import Path

import duckdb


def quelle(d: Path, t: str) -> str | None:
    if (d / f"{t}.parquet").exists():
        return f"read_parquet('{(d / f'{t}.parquet').as_posix()}')"
    if (d / t).is_dir():
        return f"read_parquet('{(d / t).as_posix()}/*/*.parquet', union_by_name = true)"
    return None


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    alt, neu = Path(sys.argv[1]), Path(sys.argv[2])
    tabellen = " ".join(sys.argv[3:]).split() or sorted({p.stem if p.is_file() else p.name for p in neu.iterdir()
                                       if not p.name.startswith(("_", ".")) and not p.name.endswith(".tmp")})
    c = duckdb.connect()
    c.execute("SET TimeZone = 'UTC'")
    gleich = True
    for t in tabellen:
        qa, qn = quelle(alt, t), quelle(neu, t)
        if not qa or not qn:
            print(f"{t}: fehlt in {'ALT' if not qa else 'NEU'}")
            gleich = False
            continue
        sa = {r[0]: r[1] for r in c.execute(f"DESCRIBE SELECT * FROM {qa}").fetchall()}
        sn = {r[0]: r[1] for r in c.execute(f"DESCRIBE SELECT * FROM {qn}").fetchall()}
        gem = [k for k in sa if k in sn]
        cols = ", ".join(f'"{k}"' for k in gem)
        na = c.execute(f"SELECT count(*) FROM {qa}").fetchall()[0][0]
        nn = c.execute(f"SELECT count(*) FROM {qn}").fetchall()[0][0]
        nur_a = c.execute(f"SELECT count(*) FROM (SELECT {cols} FROM {qa} EXCEPT ALL SELECT {cols} FROM {qn})").fetchall()[0][0]
        nur_n = c.execute(f"SELECT count(*) FROM (SELECT {cols} FROM {qn} EXCEPT ALL SELECT {cols} FROM {qa})").fetchall()[0][0]
        print(f"\n{t}: ALT {na} Zeilen, NEU {nn} Zeilen; nur in ALT {nur_a}, nur in NEU {nur_n}")
        for k in sa:
            if k not in sn:
                print(f"  Spalte fehlt in NEU: {k}")
        for k in sn:
            if k not in sa:
                print(f"  Spalte zusätzlich in NEU: {k}")
        for k in gem:
            if sa[k] != sn[k]:
                print(f"  Typ {k}: ALT {sa[k]}, NEU {sn[k]}")
        if list(sa) != list(sn):
            print("  Spaltenreihenfolge unterschiedlich")
        ok = nur_a == 0 and nur_n == 0 and set(sa) == set(sn)
        if not (nur_a or nur_n):
            gleich &= ok
            continue
        gleich = False
        # abweichende Werte je Spalte: Zeilen über gleichen Schlüssel verbinden, wenn eine eindeutige Spalte existiert
        schluessel = next((k for k in ("master_id", "betreiber_name", "quelle") if k in gem and
                           c.execute(f"SELECT count(*) = count(DISTINCT {k}) FROM {qa}").fetchall()[0][0]), None)
        if not schluessel:
            continue
        for k in gem:
            if k == schluessel:
                continue
            n = c.execute(f"""SELECT count(*) FROM {qa} a JOIN {qn} b USING ("{schluessel}")
                              WHERE a."{k}" IS DISTINCT FROM b."{k}" """).fetchall()[0][0]
            if n:
                bsp = c.execute(f"""SELECT a."{schluessel}", a."{k}", b."{k}" FROM {qa} a JOIN {qn} b USING ("{schluessel}")
                                    WHERE a."{k}" IS DISTINCT FROM b."{k}" LIMIT 3""").fetchall()
                print(f"  {k}: {n} abweichend, z. B. {bsp}")
    print("\nERGEBNIS:", "identisch" if gleich else "Unterschiede")
    return 0 if gleich else 1


if __name__ == "__main__":
    sys.exit(main())
