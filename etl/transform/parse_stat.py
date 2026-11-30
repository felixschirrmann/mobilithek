"""Transform stat: 1_bronze/pakete/*_stat -> 2_silver/dim_standort, dim_station, dim_ladepunkt, preise (quelle = stat).

    python etl/transform/parse_stat.py            # nur neue Pakete
    python etl/transform/parse_stat.py --rebuild  # Stammdaten und stat-Preise neu aufbauen

Jedes statische Paket ist ein Vollbestand. Gespeichert werden nur Änderungen (db/SCHEMA.md 4.2):
- neue oder geänderte Fassung -> neue Zeile mit gueltig_von = publicationTime, alte Fassung bekommt gueltig_bis
- Objekt fehlt im neuen Vollbestand -> gueltig_bis gesetzt (abgebaut / entfernt)
"""
from __future__ import annotations

import argparse
import hashlib
import os
import pickle
import sys
from datetime import datetime, timedelta, timezone

import pyarrow.parquet as pq

from common import (PAKETE, SILVER, price_signature, as_list, betreiber, boolean, ext_id, fetched_utc, find_all,
                    find_first, intval, load_doc, location, num, opening_hours, price_rows, publications, text,
                    ts, unwrap, val, vals)
from schemas import DIM_LADEPUNKT, DIM_STANDORT, DIM_STATION, PREISE, table

STATE_DIR = SILVER / "_state"
STATE = STATE_DIR / "stat_state.pkl"   # {"last_file": {abo: name}, "price": {...}}
DIMS = {"standort": (DIM_STANDORT, "site_id"), "station": (DIM_STATION, "station_id"),
        "ladepunkt": (DIM_LADEPUNKT, "point_id")}
META = {"sub", "betreiber", "fetched_utc", "source_file", "gueltig_von", "gueltig_bis", "hash", "last_updated"}


def fingerprint(row: dict, schema) -> str:
    return hashlib.sha1(repr([row.get(f.name) for f in schema if f.name not in META]).encode()).hexdigest()


def operator_of(o):
    op = unwrap(o.get("operator")) if isinstance(o, dict) and o.get("operator") else None
    if not op:
        return None, None
    return ext_id(op, "operatorId") or find_first(op.get("externalIdentifier", {}), "identifier"), \
        text(op.get("legalName")) or text(op.get("name"))


def parse_package(doc):
    """Vollbestand -> (standorte, stationen, ladepunkte, preise, publication_time, bna)."""
    sites_out, st_out, pt_out, pr_out = [], [], [], []
    pub_time = bna = None
    for pub in publications(doc, "TablePublication"):
        pub_time = ts(pub.get("publicationTime")) or pub_time
        bna = val((pub.get("publicationCreator") or {}).get("nationalIdentifier")) or bna
        rates = {r.get("idG"): r for v in find_all(pub, "energyRate") for r in map(unwrap, as_list(v))
                 if isinstance(r, dict) and r.get("idG")}

        def point_rates(ee):
            out = []
            for e in as_list(ee):  # nicht unwrap(): würde {"energyRateByReference": {...}} auflösen
                if not isinstance(e, dict):
                    continue
                out += [unwrap(r) for r in as_list(e.get("energyRate"))]
                out += [rates[r.get("idG")] for r in as_list(e.get("energyRateByReference"))
                        if isinstance(r, dict) and r.get("idG") in rates]
            return out

        for site in (unwrap(s) for v in find_all(pub, "energyInfrastructureSite") for s in as_list(v)):
            sid = site.get("idG")
            op_id, op_name = operator_of(site)
            loc = location(site)
            sites_out.append({
                "operator_bna": bna, "site_id": sid, "site_name": text(site.get("name")),
                "site_type": val(site.get("typeOfSite")), "brand": text(site.get("brand")),
                "operator_id": op_id, "operator_name": op_name,
                "owner_name": text(unwrap(site.get("owner") or {}).get("name")) if site.get("owner") else None,
                **{k: loc.get(k) for k in ("lat", "lon", "street", "postcode", "city", "country", "nuts", "timezone")},
                "opening_hours": opening_hours(site), "accessibility": vals(site.get("accessibility")),
                "last_updated": ts(site.get("lastUpdated")),
            })
            for st in (unwrap(x) for x in as_list(site.get("energyInfrastructureStation"))):
                stid = st.get("idG")
                sop_id, sop_name = operator_of(st)
                sloc = location(st)
                st_out.append({
                    "site_id": sid, "station_id": stid, "bnetza_id": ext_id(st, "stationIdBNetzA"),
                    "total_max_kw": (num(st.get("totalMaximumPower")) or 0) / 1000 if st.get("totalMaximumPower") else None,
                    "number_of_points": intval(st.get("numberOfRefillPoints")),
                    "auth_methods": vals(st.get("authenticationAndIdentificationMethods")),
                    "parking_spaces": sum(intval(p.get("numberOfSpaces")) or 0
                                          for p in map(unwrap, as_list(st.get("dedicatedParkingSpaces")))
                                          if isinstance(p, dict)) or None,
                    "roofed": boolean((st.get("amenities") or {}).get("roofed")),
                    "illuminated": boolean((st.get("amenities") or {}).get("illuminated")),
                    "vehicle_categories": vals(list(find_all(st.get("applicableForVehicles"), "euVehicleCategory"))[0])
                    if list(find_all(st.get("applicableForVehicles"), "euVehicleCategory")) else None,
                    "operator_id": sop_id, "operator_name": sop_name,
                    **{k: sloc.get(k) for k in ("lat", "lon", "street", "postcode", "city", "country", "nuts")},
                    "opening_hours": opening_hours(st), "last_updated": ts(st.get("lastUpdated")),
                })
                station_rates = point_rates(st.get("electricEnergy"))
                for rp in (unwrap(x) for x in as_list(st.get("refillPoint"))):
                    pid = rp.get("idG")
                    conns = [unwrap(c) for c in as_list(rp.get("connector"))]
                    powers = [num(c.get("maxPowerAtSocket")) for c in conns if num(c.get("maxPowerAtSocket"))]
                    pt_out.append({
                        "site_id": sid, "station_id": stid, "point_id": pid, "evse_id": ext_id(rp, "evse"),
                        "current_type": val(rp.get("currentType")),
                        "max_power_kw": max(powers) / 1000 if powers else None,
                        "connectors": vals([c.get("connectorType") for c in conns]),
                        "number_of_connectors": intval(rp.get("numberOfConnectors")) or (len(conns) or None),
                        "voltage": max([num(c.get("voltage")) for c in conns if num(c.get("voltage"))], default=None),
                        "max_current": max([num(c.get("maximumCurrent")) for c in conns if num(c.get("maximumCurrent"))],
                                           default=None),
                        "charging_mode": vals(rp.get("chargingMode")), "usage_type": vals(rp.get("usageType")),
                        "green_energy": boolean(find_first(rp.get("electricEnergy"), "isGreenEnergy")),
                        "smart_charging": vals(rp.get("smartRechargingServices")),
                        "last_updated": ts(rp.get("lastUpdated")),
                    })
                    for rate in (point_rates(rp.get("electricEnergy")) or station_rates):
                        pr_out += price_rows(rate, {"point_id": pid}, "stat")
    return sites_out, st_out, pt_out, pr_out, pub_time, bna


def load_dim(name):
    path = SILVER / f"dim_{name}.parquet"
    return pq.read_table(path).to_pylist() if path.exists() else []


def scd_merge(existing: list[dict], new_rows: list[dict], sub: str, key: str, schema, at: datetime, base: dict):
    """Vollbestand eines Abos in die Änderungshistorie einarbeiten. Liefert (rows, neu, geändert, entfernt)."""
    open_rows = {r[key]: r for r in existing if r["sub"] == sub and r["gueltig_bis"] is None}
    seen, added, changed = set(), 0, 0
    out = list(existing)
    for r in new_rows:
        k = r.get(key)
        if k is None or k in seen:
            continue
        seen.add(k)
        r = {**base, **r}
        r["hash"] = fingerprint(r, schema)
        cur = open_rows.get(k)
        if cur is not None and cur["hash"] == r["hash"]:
            continue
        if cur is not None:
            cur["gueltig_bis"] = at
            changed += 1
        else:
            added += 1
        r["gueltig_von"], r["gueltig_bis"] = at, None
        out.append(r)
    removed = 0
    for k, cur in open_rows.items():
        if k not in seen:
            cur["gueltig_bis"] = at
            removed += 1
    return out, added, changed, removed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true")
    args = ap.parse_args()
    if args.rebuild:
        for n in DIMS:
            (SILVER / f"dim_{n}.parquet").unlink(missing_ok=True)
        for f in (SILVER / "preise").glob("stat-*.parquet"):
            f.unlink()
        STATE.unlink(missing_ok=True)

    st = pickle.loads(STATE.read_bytes()) if STATE.exists() else {"last_file": {}, "price": {}}
    dims = {n: load_dim(n) for n in DIMS}
    cutoff = f"{datetime.now(timezone.utc) - timedelta(minutes=2):%Y%m%dT%H%M%S}"
    todo = sorted((f for d in PAKETE.iterdir() if d.name.endswith("_stat") for f in d.rglob("*.json.gz")
                   if f.name > st["last_file"].get(d.name, "") and f.name[:15] < cutoff),
                  key=lambda f: (f.parts[-5], f.name))
    prices, report = [], []
    for f in todo:
        sub, rel = f.parts[-5], f.relative_to(PAKETE).as_posix()
        try:
            sites, stations, points, prs, pub_time, bna = parse_package(load_doc(f))
        except Exception as e:
            report.append(f"{sub}: FEHLER {type(e).__name__}: {e}")
            continue
        at = pub_time or fetched_utc(f)
        base = {"sub": sub, "betreiber": betreiber(sub), "fetched_utc": fetched_utc(f), "source_file": rel}
        msg = []
        for name, rows in (("standort", sites), ("station", stations), ("ladepunkt", points)):
            schema, key = DIMS[name]
            dims[name], a, c, r = scd_merge(dims[name], rows, sub, key, schema, at, base)
            msg.append(f"{name} +{a} ~{c} -{r}")
        # Preise: je Ladepunkt nur bei geänderter Signatur
        by_point = {}
        for p in prs:
            by_point.setdefault(p["point_id"], []).append(p)
        np = 0
        for pid, rows in by_point.items():
            sig, rows = price_signature(rows)
            if st["price"].get(("stat", sub, pid)) != sig:
                st["price"][("stat", sub, pid)] = sig
                for r in rows:
                    r.update(base, gueltig_ab=at)
                prices.extend(rows)
                np += len(rows)
        st["last_file"][sub] = f.name
        report.append(f"{sub}: {len({p['point_id'] for p in points})} Ladepunkte | " + " | ".join(msg)
                      + f" | Preiszeilen {np}")

    if todo:
        SILVER.mkdir(parents=True, exist_ok=True)
        for name, (schema, _) in DIMS.items():
            tmp = SILVER / f"dim_{name}.parquet.tmp"  # erst vollständig schreiben, dann austauschen
            pq.write_table(table(dims[name], schema), tmp)
            os.replace(tmp, SILVER / f"dim_{name}.parquet")
        if prices:
            (SILVER / "preise").mkdir(parents=True, exist_ok=True)
            pq.write_table(table(prices, PREISE), SILVER / "preise" / f"stat-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}.parquet")
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        STATE.write_bytes(pickle.dumps(st))
    print("\n".join(report) or "stat: nichts Neues")
    print(f"stat: {len(todo)} Pakete verarbeitet")


if __name__ == "__main__":
    sys.exit(main())
