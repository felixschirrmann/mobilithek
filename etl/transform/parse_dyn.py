"""Transform dyn: 1_bronze/pakete/*_dyn -> 2_silver/status_events, 2_silver/preise (quelle = dyn).

    python etl/transform/parse_dyn.py            # nur neue Pakete
    python etl/transform/parse_dyn.py --rebuild  # status_events und dyn-Preise neu aufbauen

Nur Änderungen werden geschrieben: Der Parser merkt sich je Ladepunkt den letzten Status und die letzte
Preis-Signatur (2_silver/_state/). Wiederholt mitgeschickte, unveränderte Ladepunkte entfallen.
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

from common import (PAKETE, SILVER, price_signature, as_list, betreiber, fetched_utc, kategorie, load_doc, num,
                    price_rows, publications, ref, text, ts, unwrap, val)
from schemas import PREISE, STATUS_EVENTS, table

STATE_DIR = SILVER / "_state"
STATE = STATE_DIR / "dyn_state.pkl"          # {"last_file": {abo: name}, "status": {...}, "price": {...}}
OUT_STATUS = SILVER / "status_events"
OUT_PREISE = SILVER / "preise"
BATCH = 300  # Pakete je geschriebener Datei


def load_state():
    if STATE.exists():
        return pickle.loads(STATE.read_bytes())
    return {"last_file": {}, "status": {}, "price": {}}


def save_state(st):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_bytes(pickle.dumps(st))
    tmp.replace(STATE)


def parse_package(doc, sub, src, fetched, st, out_status, out_price, stats):
    b = betreiber(sub)
    for pub in publications(doc, "StatusPublication"):
        pub_time = ts(pub.get("publicationTime"))
        bna = val((pub.get("publicationCreator") or {}).get("nationalIdentifier"))
        base = {"sub": sub, "betreiber": b, "fetched_utc": fetched, "source_file": src}
        for site in as_list(pub.get("energyInfrastructureSiteStatus")):
            site = unwrap(site)
            site_id = ref(site)
            stations = as_list(site.get("energyInfrastructureStationStatus")) or [site]
            for station in stations:
                station = unwrap(station)
                station_id = ref(station) if station is not site else None
                for rp in as_list(station.get("refillPointStatus")):
                    rp = unwrap(rp)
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
                        "status_text": text(rp.get("statusDescription")),
                    }
                    key = (b, pid)
                    sig = (status, row["operation_status"], row["opening_status"])
                    last = st["status"].get(key)
                    # neu, wenn noch nie gesehen, oder jüngere Meldung mit anderem Inhalt
                    if last is None or (lu and last[0] and lu > last[0] and sig != last[1]):
                        out_status[lu.date() if lu else fetched.date()].append(row)
                        st["status"][key] = (lu, sig)
                        stats["status_new"] += 1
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


def flush(out_status, out_price, stamp):
    for day, rows in out_status.items():
        d = OUT_STATUS / f"datum={day.isoformat()}"
        d.mkdir(parents=True, exist_ok=True)
        pq.write_table(table(rows, STATUS_EVENTS), d / f"part-{stamp}.parquet")
    if out_price:
        OUT_PREISE.mkdir(parents=True, exist_ok=True)
        pq.write_table(table(out_price, PREISE), OUT_PREISE / f"dyn-{stamp}.parquet")
    out_status.clear()
    out_price.clear()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true")
    args = ap.parse_args()
    if args.rebuild:
        shutil.rmtree(OUT_STATUS, ignore_errors=True)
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
    out_status, out_price = defaultdict(list), []
    errors = []
    for i, f in enumerate(todo, 1):
        rel, sub = f.relative_to(PAKETE).as_posix(), f.parts[-5]
        if sub in blocked:
            continue
        try:
            parse_package(load_doc(f), sub, rel, fetched_utc(f), st, out_status, out_price, stats)
            st["last_file"][sub] = f.name
        except Exception as e:
            errors.append(f"{rel}: {type(e).__name__}: {e}")
            blocked.add(sub)
        if i % BATCH == 0 or i == len(todo):
            flush(out_status, out_price, f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S}-{i:06d}")
            save_state(st)
            print(f"  {i}/{len(todo)} Pakete", flush=True)
    if errors:
        (SILVER / "_state").mkdir(parents=True, exist_ok=True)
        with open(SILVER / "_state" / "fehler_dyn.txt", "a", encoding="utf-8") as fh:
            fh.write("\n".join(errors) + "\n")
    print(f"dyn: {len(todo)} Pakete, {stats['msgs']} Meldungen -> {stats['status_new']} Statusänderungen, "
          f"{stats['price_new']} Preiszeilen, {len(errors)} Fehler")


if __name__ == "__main__":
    sys.exit(main())
