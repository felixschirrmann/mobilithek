"""Gemeinsame Hilfsfunktionen für die Transform-Schritte (DATEX II v3, AFIR-Profil).

Die Betreiber befüllen das Profil uneinheitlich (Hüllen, Pfade, Zahlen als Text). Die Funktionen
hier suchen deshalb tolerant und typisieren selbst.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import tomllib
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
CONFIG = BASE / "config" / "config.toml"
PAKETE = BASE / "db" / "1_bronze" / "pakete"
SILVER = BASE / "db" / "2_silver"

# Status -> Kategorie (db/SCHEMA.md 4.1)
KATEGORIE = {
    "available": "frei",
    "charging": "belegt", "occupied": "belegt", "blocked": "belegt", "reserved": "belegt",
    "inoperative": "ausser_betrieb", "unavailable": "ausser_betrieb", "outOfOrder": "ausser_betrieb",
    "faulted": "ausser_betrieb",
}  # alles andere (unknown, removed, planned, ...) -> "unbekannt"


def kategorie(status: str | None) -> str:
    return KATEGORIE.get(status or "", "unbekannt")


# ---------------------------------------------------------------- Struktur
def unwrap(o):
    """{"aegiElectricChargingPoint": {...}} -> {...}  (Klassen-Hülle mit genau einem Schlüssel)."""
    while isinstance(o, dict) and len(o) == 1:
        k, v = next(iter(o.items()))
        if isinstance(v, dict) and k[:1].islower() and k not in ("reference", "status", "values", "name", "value"):
            o = v
        else:
            break
    return o


def as_list(v):
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def find_all(o, key):
    """Alle Werte zum Schlüssel `key`, beliebig tief."""
    if isinstance(o, dict):
        for k, v in o.items():
            if k == key:
                yield v
            yield from find_all(v, key)
    elif isinstance(o, list):
        for x in o:
            yield from find_all(x, key)


def find_first(o, key, default=None):
    return next(find_all(o, key), default)


def find_dict_with(o, key):
    """Erstes Dict (beliebig tief), das `key` enthält."""
    if isinstance(o, dict):
        if key in o:
            return o
        for v in o.values():
            r = find_dict_with(v, key)
            if r is not None:
                return r
    elif isinstance(o, list):
        for x in o:
            r = find_dict_with(x, key)
            if r is not None:
                return r
    return None


def publications(doc, suffix: str):
    """Publikationen finden, egal ob unter messageContainer.payload[], payload{} oder direkt.
    suffix: 'StatusPublication' (dyn) oder 'TablePublication' (stat)."""
    if isinstance(doc, dict):
        for k, v in doc.items():
            if k.endswith(suffix) and isinstance(v, dict):
                yield v
            else:
                yield from publications(v, suffix)
    elif isinstance(doc, list):
        for x in doc:
            yield from publications(x, suffix)


# ---------------------------------------------------------------- Werte
def val(v):
    """Aufzählungswert: {"value": "x"} -> "x"."""
    if isinstance(v, dict):
        return val(v.get("value"))
    if isinstance(v, list):
        return val(v[0]) if v else None
    return v


def vals(v) -> str | None:
    """Mehrere Aufzählungswerte kommagetrennt."""
    out = sorted({str(val(x)) for x in as_list(v) if val(x) is not None})  # sortiert: Reihenfolge ist keine Änderung
    return ",".join(out) or None


def text(v) -> str | None:
    """Mehrsprachiger Text {"values": [{"lang": "de", "value": "..."}]} -> deutscher (sonst erster) Text."""
    if v is None:
        return None
    if isinstance(v, str):
        return v
    if isinstance(v, list):
        return text(v[0]) if v else None
    if isinstance(v, dict):
        if "values" in v:
            items = v["values"]
            items = items.get("value", items) if isinstance(items, dict) else items
            items = as_list(items)
            de = [x for x in items if isinstance(x, dict) and x.get("lang") == "de"]
            x = (de or items or [None])[0]
            return x.get("value") if isinstance(x, dict) else x
        if "value" in v:
            return text(v["value"])
    return None


def ref(o) -> str | None:
    """ID eines Objekts oder einer Referenz."""
    o = unwrap(o)
    if not isinstance(o, dict):
        return o if isinstance(o, str) else None
    r = o.get("reference")
    if isinstance(r, dict):
        return r.get("idG") or r.get("id")
    if isinstance(r, str):
        return r
    return o.get("idG") or o.get("id")


def num(v) -> float | None:
    v = val(v)
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def intval(v) -> int | None:
    f = num(v)
    return int(f) if f is not None else None


def boolean(v) -> bool | None:
    v = val(v)
    if isinstance(v, bool):
        return v
    if isinstance(v, str) and v.lower() in ("true", "false"):
        return v.lower() == "true"
    return None


def ts(v) -> datetime | None:
    v = val(v)
    if not v or not isinstance(v, str):
        return None
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d.astimezone(timezone.utc) if d.tzinfo else d.replace(tzinfo=timezone.utc)


def ext_id(o, kind: str) -> str | None:
    """externalIdentifier mit typeOfIdentifier (extendedValueG) == kind, z. B. evseId, operatorId."""
    for e in as_list(unwrap(o).get("externalIdentifier") if isinstance(unwrap(o), dict) else None):
        t = e.get("typeOfIdentifier", {}) if isinstance(e, dict) else {}
        if kind.lower() in json.dumps(t).lower():
            return e.get("identifier")
    return None


# ---------------------------------------------------------------- Ort
def location(o) -> dict:
    """Koordinaten und Adresse aus locationReference (verschiedene Pfade je Betreiber)."""
    loc = o.get("locationReference") if isinstance(o, dict) else None
    if not loc:
        return {}
    out = {}
    c = find_dict_with(loc, "latitude")
    if c:
        out["lat"], out["lon"] = num(c.get("latitude")), num(c.get("longitude"))
    a = find_dict_with(loc, "postcode") or find_dict_with(loc, "city") or find_dict_with(loc, "addressLine")
    if a:
        out["postcode"] = val(a.get("postcode"))
        out["city"] = text(a.get("city"))
        out["country"] = val(a.get("countryCode"))
        lines = sorted(as_list(a.get("addressLine")), key=lambda x: intval(x.get("order")) or 0 if isinstance(x, dict) else 0)
        street = " ".join(t for t in (text(x.get("text")) for x in lines if isinstance(x, dict)) if t)
        out["street"] = street or None
    out["nuts"] = find_first(loc, "nutsCode")
    out["timezone"] = find_first(loc, "timeZone")
    return {k: v for k, v in out.items() if v is not None}


def opening_hours(o) -> str | None:
    oh = o.get("operatingHours") if isinstance(o, dict) else None
    if oh is None:
        return None
    if "afacOpenAllHours" in json.dumps(oh):
        return "24/7"
    return json.dumps(strip_ids(oh), ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def strip_ids(o):
    """Interne IDs (idG, versionG) entfernen – manche Betreiber vergeben sie bei jeder Veröffentlichung neu."""
    if isinstance(o, dict):
        return {k: strip_ids(v) for k, v in o.items() if k not in ("idG", "versionG")}
    if isinstance(o, list):
        return [strip_ids(x) for x in o]
    return o


# ---------------------------------------------------------------- Preise
def price_rows(rate: dict, base: dict, quelle: str) -> list[dict]:
    """Ein energyRate / energyRateUpdate -> eine Zeile je energyPrice."""
    rate = unwrap(rate)
    rr = rate.get("energyRateReference")
    rate_id = rate.get("idG") or (rr.get("idG") if isinstance(rr, dict) else None)
    common = {
        **base, "quelle": quelle, "rate_id": rate_id, "rate_last_updated": ts(rate.get("lastUpdated")),
        "rate_name": text(rate.get("rateName")), "rate_policy": val(rate.get("ratePolicy")),
        "currency": val(rate.get("applicableCurrency")),
        "payment_means": vals(find_first(rate.get("payment", {}), "paymentMeans")),
    }
    rows = []
    for ep in as_list(rate.get("energyPrice")):
        ep = unwrap(ep)
        tba = ep.get("timeBasedApplicability") or {}
        per = ep.get("overallPeriod") or {}
        tod = find_first(per, "recurringTimePeriodOfDay") or {}
        tod = as_list(tod)[0] if as_list(tod) else {}
        rows.append({
            **common,
            "price_type": val(ep.get("priceType")), "value": num(ep.get("value")),
            "tax_included": boolean(ep.get("taxIncluded")), "tax_rate": num(ep.get("taxRate")),
            "from_minute": intval(tba.get("fromMinute")), "to_minute": intval(tba.get("toMinute")),
            "price_cap": num(ep.get("priceCap")),
            "valid_from": ts(per.get("overallStartTime")), "valid_to": ts(per.get("overallEndTime")),
            "time_from": val(tod.get("startTimeOfPeriod")) if isinstance(tod, dict) else None,
            "time_to": val(tod.get("endTimeOfPeriod")) if isinstance(tod, dict) else None,
            "days": vals(list(find_all(per, "applicableDay"))[0]) if list(find_all(per, "applicableDay")) else None,
            "price_note": text(ep.get("additionalInformation")),
        })
    return rows


# Inhalt eines Preisbestandteils. Ohne rate_id / rate_last_updated: manche Betreiber vergeben beide bei
# jeder Veröffentlichung neu, ohne dass sich der Preis ändert.
PRICE_KEY = ("price_type", "value", "tax_included", "tax_rate", "from_minute", "to_minute", "price_cap",
             "valid_from", "valid_to", "time_from", "time_to", "days", "currency", "rate_policy")


def price_signature(rows: list[dict]) -> tuple[str, list[dict]]:
    """(Signatur, Zeilen ohne Dubletten) für alle Preisbestandteile eines Ladepunkts."""
    uniq = {}
    for r in rows:
        uniq.setdefault(tuple(str(r.get(k)) for k in PRICE_KEY), r)
    sig = hashlib.sha1(repr(sorted(uniq)).encode()).hexdigest()
    return sig, list(uniq.values())


# ---------------------------------------------------------------- Dateien / Konfiguration
def load_doc(path: Path):
    with gzip.open(path, "rb") as f:
        return json.loads(f.read().decode("utf-8-sig"))


def fetched_utc(path: Path) -> datetime:
    meta = path.with_name(path.name.replace(".json.gz", ".meta.json"))
    if meta.exists():
        return ts(json.loads(meta.read_text(encoding="utf-8"))["fetched_utc"])
    return datetime.strptime(path.name[:21], "%Y%m%dT%H%M%S%f").replace(tzinfo=timezone.utc)


def subscriptions() -> dict[str, dict]:
    with open(CONFIG, "rb") as f:
        return {s["name"]: s for s in tomllib.load(f).get("subscription", [])}


def betreiber(sub: str) -> str:
    for suffix in ("_dyn", "_stat"):
        if sub.endswith(suffix):
            return sub[: -len(suffix)]
    return sub
