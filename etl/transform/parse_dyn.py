"""Transform dyn: 1_bronze/pakete/*_dyn -> 2_silver/status_events, 2_silver/preise (quelle = dyn).

    python etl/transform/parse_dyn.py            # nur neue Pakete
    python etl/transform/parse_dyn.py --rebuild  # status_events und dyn-Preise neu aufbauen

Nur Änderungen werden geschrieben: Der Parser merkt sich je Ladepunkt den letzten Status und die letzte
Preis-Signatur (2_silver/_state/). Wiederholt mitgeschickte, unveränderte Ladepunkte entfallen.

Gesamtstände (db/SCHEMA.md 4.11): Pakete mit codedExchangeProtocol snapshotPull/snapshotPush gelten als
vollständig, wenn sie mindestens VOLL_ANTEIL der bisher gemeldeten Ladepunkte des Angebots enthalten. Daraus
geschriebene Zeilen tragen aus_gesamtstand = true; Ladepunkte, die darin fehlen, erhalten den Status
nicht_gemeldet. Je Gesamtstand-Paket (und je Paket ohne messageContainer) eine Zeile in 2_silver/gesamtstaende.
"""
from __future__ import annotations

import argparse
import hashlib
import pickle
import shutil
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import pyarrow.parquet as pq

from common import (PAKETE, SILVER, price_signature, as_list, betreiber, fetched_utc, find_first, kategorie, load_doc,
                    num, price_rows, publications, ref, text, ts, unwrap, val)
from schemas import GESAMTSTAENDE, PREISE, STATUS_EVENTS, table

STATE_DIR = SILVER / "_state"
STATE = STATE_DIR / "dyn_state.pkl"  # {"last_file": {abo: name}, "status": {...}, "price": {...}, "lp": {betreiber: set}}
OUT_STATUS = SILVER / "status_events"
OUT_PREISE = SILVER / "preise"
OUT_GESAMT = SILVER / "gesamtstaende"
BATCH = 300  # Pakete je geschriebener Datei
SNAPSHOT = ("snapshotPull", "snapshotPush")
VOLL_ANTEIL = 0.8  # Gesamtstand gilt als vollständig ab diesem Anteil der bisher gemeldeten Ladepunkte
NICHT_GEMELDET = "nicht_gemeldet"


def load_state():
    st = pickle.loads(STATE.read_bytes()) if STATE.exists() else {"last_file": {}, "status": {}, "price": {}}
    if "lp" not in st:  # gemeldete Ladepunkte je Angebot (ohne nicht_gemeldet), aus älteren Ständen ableiten
        st["lp"] = defaultdict(set)
        for (b, pid), (_, sig) in st["status"].items():
            if sig[0] != NICHT_GEMELDET:
                st["lp"][b].add(pid)
    return st


def austausch(doc) -> tuple[bool, str | None]:
    """(messageContainer vorhanden, codedExchangeProtocol)."""
    mc = doc.get("messageContainer") if isinstance(doc, dict) else None
    if not isinstance(mc, dict):
        return False, None
    return True, val(find_first(mc.get("exchangeInformation") or {}, "codedExchangeProtocol"))


def punkte(doc):
    """Alle Ladepunkt-Meldungen eines Pakets: (publication, site_id, station_id, station, refillPoint)."""
    for pub in publications(doc, "StatusPublication"):
        for site in as_list(pub.get("energyInfrastructureSiteStatus")):
            site = unwrap(site)
            site_id = ref(site)
            stations = as_list(site.get("energyInfrastructureStationStatus")) or [site]
            for station in stations:
                station = unwrap(station)
                station_id = ref(station) if station is not site else None
                for rp in as_list(station.get("refillPointStatus")):
                    yield pub, site_id, station_id, station, unwrap(rp)


def save_state(st):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_bytes(pickle.dumps(st))
    tmp.replace(STATE)


def parse_package(doc, sub, src, fetched, st, out_status, out_price, stats, out_gesamt=None):
    b = betreiber(sub)
    base = {"sub": sub, "betreiber": b, "fetched_utc": fetched, "source_file": src}
    container, protokoll = austausch(doc)
    meldungen = list(punkte(doc))
    pids = {ref(rp) for *_, rp in meldungen}
    lp = st.setdefault("lp", defaultdict(set)).setdefault(b, set())
    n_bekannt = len(lp)
    voll = protokoll in SNAPSHOT and len(pids) >= VOLL_ANTEIL * n_bekannt
    n_korrektur = 0
    pub_time0 = None
    for pub, site_id, station_id, station, rp in meldungen:
        pub_time = ts(pub.get("publicationTime"))
        pub_time0 = pub_time0 or pub_time
        bna = val((pub.get("publicationCreator") or {}).get("nationalIdentifier"))
        pid = ref(rp)
        stats["msgs"] += 1
        status = val(rp.get("status"))
        lu = ts(rp.get("lastUpdated")) or ts(station.get("lastUpdated")) or pub_time
        row = {
            **base, "publication_time": pub_time, "operator_bna": bna, "site_id": site_id,
            "station_id": station_id, "point_id": pid, "status": status,
            "status_kategorie": kategorie(status), "operation_status": val(rp.get("operationStatus")),
            "opening_status": val(rp.get("openingStatus")), "last_updated": lu,
            "current_power_kw": (num(rp.get("currentChargingPower")) or 0) / 1000
            if rp.get("currentChargingPower") is not None else None,
            "remaining_min": num(rp.get("remainingChargingTime")),
            "status_text": text(rp.get("statusDescription")), "aus_gesamtstand": voll,
        }
        key = (b, pid)
        sig = (status, row["operation_status"], row["opening_status"])
        last = st["status"].get(key)
        wieder = last is not None and last[1][0] == NICHT_GEMELDET
        if wieder and not (lu and lu > last[0]):
            row["last_updated"] = lu = fetched  # wieder gemeldet mit altem Zeitstempel: gilt ab Abruf
        # neu, wenn noch nie gesehen, wieder gemeldet, oder jüngere Meldung mit anderem Inhalt
        if last is None or wieder or (lu and last[0] and lu > last[0] and sig != last[1]):
            out_status[lu.date() if lu else fetched.date()].append(row)
            st["status"][key] = (lu, sig)
            stats["status_new"] += 1
            if voll and last is not None:
                n_korrektur += 1
        elif last is not None and lu and last[0] and lu > last[0]:
            st["status"][key] = (lu, sig)  # gleicher Inhalt, nur Zeit fortschreiben

        prows = []
        for eru in as_list(rp.get("energyRateUpdate")):
            prows += price_rows(eru, {**base, "point_id": pid}, "dyn")
        if prows:
            sig_p, prows = price_signature(prows)
            if st["price"].get(("dyn", b, pid)) != sig_p:
                st["price"][("dyn", b, pid)] = sig_p
                for r in prows:
                    r["gueltig_ab"] = lu
                out_price.extend(prows)
                stats["price_new"] += len(prows)

    lp |= pids
    fehlend = lp - pids if voll else set()
    for pid in sorted(fehlend):  # im vollständigen Gesamtstand nicht enthalten -> nicht mehr gemeldet
        out_status[fetched.date()].append({
            **base, "publication_time": pub_time0, "point_id": pid, "status": NICHT_GEMELDET,
            "status_kategorie": kategorie(NICHT_GEMELDET), "last_updated": fetched, "aus_gesamtstand": True})
        st["status"][(b, pid)] = (fetched, (NICHT_GEMELDET, None, None))
        stats["status_new"] += 1
    lp -= fehlend
    stats["nicht_gemeldet"] += len(fehlend)
    if protokoll in SNAPSHOT:
        stats["gesamt_voll" if voll else "gesamt_teil"] += 1
    if out_gesamt is not None and (protokoll in SNAPSHOT or not container):
        out_gesamt.append({**base, "publication_time": pub_time0, "container": container, "protokoll": protokoll,
                           "n_lp": len(pids), "n_bekannt": n_bekannt, "vollstaendig": voll,
                           "n_korrektur": n_korrektur, "n_nicht_gemeldet": len(fehlend)})


def flush(out_status, out_price, stamp, out_gesamt=None):
    for day, rows in out_status.items():
        d = OUT_STATUS / f"datum={day.isoformat()}"
        d.mkdir(parents=True, exist_ok=True)
        pq.write_table(table(rows, STATUS_EVENTS), d / f"part-{stamp}.parquet")
    if out_price:
        OUT_PREISE.mkdir(parents=True, exist_ok=True)
        pq.write_table(table(out_price, PREISE), OUT_PREISE / f"dyn-{stamp}.parquet")
    if out_gesamt:
        OUT_GESAMT.mkdir(parents=True, exist_ok=True)
        pq.write_table(table(out_gesamt, GESAMTSTAENDE), OUT_GESAMT / f"dyn-{stamp}.parquet")
        out_gesamt.clear()
    out_status.clear()
    out_price.clear()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true")
    args = ap.parse_args()
    if args.rebuild:
        shutil.rmtree(OUT_STATUS, ignore_errors=True)
        shutil.rmtree(OUT_GESAMT, ignore_errors=True)
        for f in OUT_PREISE.glob("dyn-*.parquet"):
            f.unlink()
        STATE.unlink(missing_ok=True)

    st = load_state()
    # Dateiname = UTC-Abrufzeit -> je Abo alles nach der zuletzt verarbeiteten Datei; jüngste 2 min auslassen
    cutoff = f"{datetime.now(timezone.utc) - timedelta(minutes=2):%Y%m%dT%H%M%S}"
    todo = sorted((f for d in PAKETE.iterdir() if d.name.endswith("_dyn") for f in d.rglob("*.json.gz")
                   if f.name > st["last_file"].get(d.name, "") and f.name[:15] < cutoff),
                  key=lambda f: (f.name, f.parts[-5]))  # chronologisch über alle Abos
    blocked = set()  # Abos mit Lesefehler: dort nicht weiter vorrücken, nächster Lauf versucht es erneut
    stats = defaultdict(int)
    out_status, out_price, out_gesamt = defaultdict(list), [], []
    errors = []
    for i, f in enumerate(todo, 1):
        rel, sub = f.relative_to(PAKETE).as_posix(), f.parts[-5]
        if sub in blocked:
            continue
        try:
            parse_package(load_doc(f), sub, rel, fetched_utc(f), st, out_status, out_price, stats, out_gesamt)
            st["last_file"][sub] = f.name
        except Exception as e:
            errors.append(f"{rel}: {type(e).__name__}: {e}")
            blocked.add(sub)
        if i % BATCH == 0 or i == len(todo):
            flush(out_status, out_price, f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S}-{i:06d}", out_gesamt)
            save_state(st)
            print(f"  {i}/{len(todo)} Pakete", flush=True)
    if errors:
        (SILVER / "_state").mkdir(parents=True, exist_ok=True)
        with open(SILVER / "_state" / "fehler_dyn.txt", "a", encoding="utf-8") as fh:
            fh.write("\n".join(errors) + "\n")
    print(f"dyn: {len(todo)} Pakete, {stats['msgs']} Meldungen -> {stats['status_new']} Statusänderungen, "
          f"{stats['price_new']} Preiszeilen, Gesamtstände {stats['gesamt_voll']} vollständig / "
          f"{stats['gesamt_teil']} teilweise, {stats['nicht_gemeldet']} nicht mehr gemeldet, {len(errors)} Fehler")


if __name__ == "__main__":
    sys.exit(main())
