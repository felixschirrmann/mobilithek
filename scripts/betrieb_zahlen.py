"""Zahlenblock im Abschnitt "Datenstand" von BETRIEB.md (nur lokal, nicht im Repo) neu berechnen.

    .venv\\Scripts\\python scripts\\betrieb_zahlen.py          schreibt BETRIEB.md, nur wenn sich eine Zahl geändert hat
    .venv\\Scripts\\python scripts\\betrieb_zahlen.py --probe  zeigt nur den neuen Block

Ersetzt wird nur der Text zwischen den Markierungen ANFANG und ENDE. Die Zahlen sind gerundet, damit die Datei nicht bei
jedem Lauf neu geschrieben wird; der Zeitpunkt im Block ist der der letzten Änderung.
Quellen: Größen und Platte von der VM (eine SSH-Abfrage, nur lesend), Tabellen und Abrufprotokoll aus der Kopie in db/.
Läuft aus scripts/sync_vm.py nach jedem Abgleich, der die Tabellen gespiegelt hat.
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import shutil
import subprocess
import sys
import tomllib
from collections import defaultdict
from pathlib import Path

import duckdb

from sync_vm import HOST, NO_WINDOW, REMOTE_DB, SSH

BASE = Path(__file__).resolve().parents[1]
DB = BASE / "db"
BETRIEB = BASE / "BETRIEB.md"
ANFANG = "<!-- zahlen:anfang (scripts/betrieb_zahlen.py, nicht von Hand ändern) -->"
ENDE = "<!-- zahlen:ende -->"
GB = 1024 ** 3
MITTEL_TAGE = 7  # Archivtage, aus denen das Wachstum gemittelt wird
MONATE = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
          "November", "Dezember")


def zahl(x: float, stellen: int = 0) -> str:
    return f"{x:,.{stellen}f}".translate(str.maketrans(",.", ".,"))


def spanne(werte: list[float], stellen: int = 0) -> str:
    a, b = zahl(min(werte), stellen), zahl(max(werte), stellen)
    return a if a == b else f"{a}–{b}"


def vm_werte() -> dict:
    """Platte (belegt, frei), Ordnergrößen und je Archivtag (Anzahl, Bytes)."""
    if not HOST:
        raise RuntimeError("Ziel-VM unbekannt (config/vm_host.txt)")
    out = subprocess.run(SSH + [f"cd {REMOTE_DB} && df -B1 --output=used,avail . | tail -1 && "
                                "du -sb 1_bronze/abrufe 2_silver 3_gold _dbt && echo ARCHIV && "
                                "find 1_bronze/archiv -name '*.tar' -printf '%f\\t%s\\n'"],
                         check=True, capture_output=True, text=True, timeout=60, creationflags=NO_WINDOW).stdout
    kopf, archiv = out.split("ARCHIV\n")
    zeilen = kopf.splitlines()
    belegt, frei = map(int, zeilen[0].split())
    ordner = {name: int(groesse) for groesse, name in (z.split("\t") for z in zeilen[1:])}
    tage: dict[dt.date, list[int]] = defaultdict(lambda: [0, 0])
    for z in archiv.splitlines():
        name, groesse = z.split("\t")
        tag = dt.datetime.strptime(name.removesuffix(".tar").rsplit("_", 1)[1], "%Y%m%d").date()
        tage[tag][0] += 1
        tage[tag][1] += int(groesse)
    return {"belegt": belegt, "frei": frei, "ordner": ordner, "archiv": dict(sorted(tage.items()))}


def pakete_am(tag: dt.date, datei: Path) -> int:
    """Erfolgreich geholte Pakete eines UTC-Tages laut Abrufprotokoll (zeitlich sortiert, daher Binärsuche)."""
    with open(datei, "rb") as f:
        def anfang(grenze: bytes) -> int:
            lo, hi = 0, datei.stat().st_size
            while lo < hi:
                mitte = (lo + hi) // 2
                f.seek(mitte)
                f.readline()  # angeschnittene Zeile
                z = f.readline()
                if z and (z[:10] < grenze or not z[:1].isdigit()):
                    lo = mitte + 1
                else:
                    hi = mitte
            f.seek(lo)
            f.readline()
            return f.tell()

        a = anfang(tag.isoformat().encode())
        b = anfang((tag + dt.timedelta(days=1)).isoformat().encode())
        f.seek(a)
        # ts_utc,name,http,bytes,ms,file,error
        return sum(1 for z in f.read(b - a).splitlines() if (t := z.split(b",")) and len(t) > 5 and t[5])


def tabellen_werte() -> dict:
    con = duckdb.connect()
    gold = (DB / "3_gold").as_posix()
    silver = (DB / "2_silver").as_posix()

    def eins(sql: str):
        return con.sql(sql).fetchall()[0][0]

    # der jüngste Tag läuft noch
    vorgaenge = con.sql(f"""
        SELECT datum, count(*) FROM '{gold}/fct_ladevorgang/*/*.parquet'
        WHERE plausibel AND ist_statusquelle GROUP BY 1 ORDER BY 1 DESC LIMIT {MITTEL_TAGE} OFFSET 1""").fetchall()
    return {
        "status": eins(f"SELECT sum(num_rows) FROM parquet_file_metadata('{silver}/status_events/*/*.parquet')"),
        "ladepunkte": eins(f"SELECT count(*) FROM '{gold}/dim_ladepunkt.parquet' WHERE gemeldet"),
        "betreiber": eins(f"SELECT count(*) FROM '{gold}/dim_betreiber.parquet'"),
        "vorgaenge": vorgaenge,
        "stand": dt.datetime.fromtimestamp((DB / "3_gold" / "dim_ladepunkt.parquet").stat().st_mtime),
    }


def platte_voll(frei: float, archiv: dict[dt.date, int], je_tag: float, rest_je_tag: float, behalten: int,
                heute: dt.date) -> dt.date | None:
    """Tag, an dem die VM-Platte voll ist; None, wenn sie mindestens ein Jahr reicht.

    Täglich kommen je_tag (Archive) und rest_je_tag (Tabellen, Protokolle) dazu, Archive älter als behalten Tage fallen weg."""
    bestand = dict(archiv)
    for i in range(1, 366):
        tag = heute + dt.timedelta(days=i)
        neu = tag - dt.timedelta(days=1)  # gepackt wird der abgeschlossene Vortag
        if neu not in bestand:
            bestand[neu] = je_tag
            frei -= je_tag
        frei -= rest_je_tag
        for alt in [t for t in bestand if (tag - t).days > behalten]:
            frei += bestand.pop(alt)
        if frei <= 0:
            return tag
    return None


def block(vm: dict, tab: dict, n_pakete: int, abos: list[bool], behalten: int, laptop_frei: float,
          jetzt: dt.datetime) -> str:
    tage = list(vm["archiv"])
    letzte = tage[-MITTEL_TAGE:]
    je_tag = sum(vm["archiv"][t][1] for t in letzte) / len(letzte)
    archiv = sum(b for _, b in vm["archiv"].values())
    o = vm["ordner"]
    rest_je_tag = sum(o.values()) / max((jetzt.date() - tage[0]).days, 1)  # seit Beginn gleichmäßig gewachsen
    voll = platte_voll(vm["frei"], {t: b for t, (_, b) in vm["archiv"].items()}, je_tag, rest_je_tag, behalten, jetzt.date())
    voller_vorrat = f"{behalten} Tage Archive brauchen ≈ {zahl(round(behalten * je_tag / GB, -1))} GB, dazu kommen " \
                    f"≈ {zahl((vm['belegt'] - archiv) / GB)} GB für alles andere und das Wachstum der Tabellen."
    if voll:
        prognose = (f"**Bei gleichbleibender Datenmenge ist die Platte etwa im {MONATE[voll.month - 1]} {voll.year} voll:** "
                    f"{voller_vorrat} Abhilfe: `TAGE` in `vm/rohdaten_aufraeumen.sh` senken.")
    else:
        prognose = f"Bei gleichbleibender Datenmenge reicht die Platte mindestens ein Jahr: {voller_vorrat}"
    erster, letzter = tab["vorgaenge"][-1][0], tab["vorgaenge"][0][0]
    return f"""\
Automatisch berechnet, letzte Änderung {jetzt:%d.%m.%Y, %H:%M} Uhr (Silver und Gold: Stand {tab['stand']:%d.%m.%Y, %H:%M} Uhr). \
Daten seit 29.11.2026, 13:22 Uhr.

| Schicht | Inhalt | Größe (VM) |
|---|---|---|
| `db/1_bronze/pakete` | lose Pakete der letzten Tage; ≈ {zahl(round(n_pakete, -3))} Pakete am {tage[-1]:%d.%m.} (UTC) | nicht gemessen |
| `db/1_bronze/archiv` | {zahl(sum(n for n, _ in vm['archiv'].values()))} Tagesarchive; letzte {len(letzte)} Tage: \
{spanne([vm['archiv'][t][0] for t in letzte])} Archive und {spanne([vm['archiv'][t][1] / GB for t in letzte], 1)} GB pro Tag | {zahl(archiv / GB)} GB |
| `db/1_bronze/abrufe` | Abrufprotokolle | {zahl(o['1_bronze/abrufe'] / GB, 1)} GB |
| `db/2_silver` | Stammdaten mit Verlauf, ≈ {zahl(tab['status'] / 1e6)} Mio. Statusänderungen | {zahl(o['2_silver'] / GB, 1)} GB |
| `db/3_gold` | ≈ {zahl(round(tab['ladepunkte'], -2))} gemeldete reale Ladepunkte, {zahl(tab['betreiber'])} Betreiber, \
≈ {spanne([round(n / 5000) * 5000 for _, n in tab['vorgaenge']])} plausible Ladevorgänge pro Tag \
({erster:%d.%m.}–{letzter:%d.%m.}, ohne Dubletten) | {zahl(o['3_gold'] / GB, 1)} GB |
| `db/_dbt` (nur VM) | Arbeits-DB von dbt (alle Zwischenstände) | {zahl(o['_dbt'] / GB, 1)} GB |

VM-Platte: {zahl(vm['belegt'] / GB)} GB belegt, {zahl(vm['frei'] / GB)} GB frei. Archive werden nach {behalten} Tagen gelöscht. {prognose}
Laptop: wächst um ≈ {zahl(je_tag / GB)} GB pro Tag (vor allem Archive), ≈ {zahl(round(laptop_frei / GB, -1))} GB frei.

Abos laut `config/config.toml`: {len(abos)}, davon {sum(abos)} aktiv und {len(abos) - sum(abos)} deaktiviert."""


def ohne_zeit(text: str) -> str:
    return re.sub(r"letzte Änderung .*? Uhr\)", "", text, count=1)


def einsetzen(md: str, neu: str) -> str:
    """Block zwischen den Markierungen ersetzen; unverändert, wenn nur die Zeitangaben abweichen."""
    if md.count(ANFANG) != 1 or md.count(ENDE) != 1 or md.index(ANFANG) > md.index(ENDE):
        raise RuntimeError("Markierungen zahlen:anfang / zahlen:ende fehlen in BETRIEB.md oder sind doppelt")
    vorn, rest = md.split(ANFANG)
    alt, hinten = rest.split(ENDE)
    if ohne_zeit(alt.strip()) == ohne_zeit(neu.strip()):
        return md
    return f"{vorn}{ANFANG}\n{neu}\n{ENDE}{hinten}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true", help="nichts schreiben, nur den neuen Block zeigen")
    args = ap.parse_args()
    vm = vm_werte()
    tab = tabellen_werte()
    n_pakete = pakete_am(max(vm["archiv"]), DB / "1_bronze" / "abrufe" / "polls.csv")
    config = tomllib.loads((BASE / "config" / "config.toml").read_text(encoding="utf-8"))
    abos = [a.get("enabled", True) for a in config["subscription"]]
    m = re.search(r"^TAGE=\$\{TAGE:-(\d+)\}", (BASE / "vm" / "rohdaten_aufraeumen.sh").read_text(encoding="utf-8"), re.M)
    if not m:
        raise RuntimeError("TAGE in vm/rohdaten_aufraeumen.sh nicht gefunden")
    neu = block(vm, tab, n_pakete, abos, int(m.group(1)), shutil.disk_usage(BASE).free, dt.datetime.now())
    if args.probe:
        print(neu)
        return 0
    # erst jetzt lesen: Änderungen von Hand während der Messung bleiben erhalten; Zeilenenden (CRLF) beibehalten
    roh = BETRIEB.read_bytes().decode("utf-8")
    crlf = "\r\n" in roh
    alt = roh.replace("\r\n", "\n")
    md = einsetzen(alt, neu)
    if md != alt:
        tmp = BASE / "logs" / "BETRIEB.md.tmp"
        tmp.write_bytes((md.replace("\n", "\r\n") if crlf else md).encode("utf-8"))
        tmp.replace(BETRIEB)
    print("aktualisiert" if md != alt else "unverändert")
    return 0


if __name__ == "__main__":
    sys.exit(main())
