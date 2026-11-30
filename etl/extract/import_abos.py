"""Abos aus dem Mobilithek-Aktivitätsprotokoll (LogReport_*.csv) in einen config-Vorschlag übernehmen.

    python etl/extract/import_abos.py abo/LogReport_2026-11-29-1427.csv

Schreibt config/config.vorschlag.toml (config.toml bleibt unverändert) und zeigt eine Übersicht.
- Bestehende Abos aus config.toml behalten Namen und Reihenfolge.
- Aktive Abos: enabled = true. Beantragte (REQUESTED): enabled = false, bis der Betreiber freigibt.
- Name = Kurzname des Betreibers + _dyn / _stat, damit statische und dynamische Abos zusammenpassen.
- Die Datei enthält persönliche Daten (Name, E-Mail) – sie wird nur lokal gelesen.
"""
from __future__ import annotations

import csv
import re
import sys
import tomllib
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
CONFIG = BASE / "config" / "config.toml"
OUT = BASE / "config" / "config.vorschlag.toml"

DYN = re.compile(r"(?i)\b(dyn|dynamic|dynamisch)\b|-dyn-|recharging-dynamic")
STAT = re.compile(r"(?i)\b(stat|static|statisch)\b|-stat-|recharging-static")
TEST = re.compile(r"(?i)test|-qa\b")
DROP = {"afir", "recharging", "dyn", "dynamic", "dynamisch", "stat", "static", "statisch", "data", "cpo",
        "ladepunktdaten", "gmbh", "ug", "kg", "co", "ohg", "eg", "mbh", "json", "v2", "v3",
        "operations"}


def kind_of(offer: str) -> str | None:
    if DYN.search(offer):
        return "dynamic"
    if STAT.search(offer):
        return "static"
    return None


def slug(offer: str) -> str:
    words = re.findall(r"[a-z0-9äöüß]+", offer.lower().replace("&", " "))
    words = [w for w in words if w not in DROP] or ["abo"]
    s = "_".join(words)
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(a, b)
    return s[:40].strip("_")


def main(logfile: str) -> None:
    rows = list(csv.DictReader(open(logfile, encoding="utf-8-sig"), delimiter=";"))
    # Betreiber nur aus Datenabruf-Ereignissen: bei Abo-Ereignissen steht dort das eigene Konto
    operator = {r["Datenangebot-ID"]: r["Resource Organisation Name"].strip() for r in rows
                if r["Log Ereignis Typ"] == "Inhaltsdaten Lesezugriff API" and r["Datenangebot-ID"]}
    created = {}
    for r in rows:
        if r["Log Ereignis Typ"] != "Subscription Schreibzugriff" or r["Status"] != "SUCCESS":
            continue
        if not r["Abonnement-ID"]:
            continue
        status = "REQUESTED" if "REQUESTED" in r["Nachricht"] else "ACTIVE"
        created[r["Abonnement-ID"]] = {"offer": r["Angebot"].strip(), "offer_id": r["Datenangebot-ID"],
                                       "operator": operator.get(r["Datenangebot-ID"], ""), "status": status}

    with open(CONFIG, "rb") as f:
        cfg = tomllib.load(f)
    existing = {str(s["id"]): s for s in cfg.get("subscription", [])}
    used = {s["name"] for s in existing.values()}

    new = []
    for sid, a in created.items():
        if sid in existing:
            continue
        kind = kind_of(a["offer"])
        base = slug(a["offer"]) + {"dynamic": "_dyn", "static": "_stat", None: ""}[kind]
        name, i = base, 2
        while name in used:
            name, i = f"{base}_{i}", i + 1
        used.add(name)
        new.append({"name": name, "id": sid, "kind": kind or "dynamic", "kind_unklar": kind is None,
                    "enabled": a["status"] == "ACTIVE", "test": bool(TEST.search(a["offer"])), **a})
    new.sort(key=lambda x: (x["name"].rsplit("_", 1)[0], x["kind"]))

    # Kopf (client-Block etc.) aus config.toml übernehmen, bis zum ersten Abo-Block
    head = CONFIG.read_text(encoding="utf-8").split("[[subscription]]")[0].rstrip()
    lines = [head, "", "# ---- bisherige Abos ----"]
    for s in cfg.get("subscription", []):
        lines += ["", "[[subscription]]", f'name = "{s["name"]}"', f'id = "{s["id"]}"', f'kind = "{s["kind"]}"']
        if "enabled" in s:
            lines.append(f'enabled = {str(s["enabled"]).lower()}')
    lines += ["", "# ---- importiert aus " + Path(logfile).name + " ----"]
    for s in new:
        notes = [s["offer"]] + ([s["operator"]] if s["operator"] else [])
        if not s["enabled"]:
            notes.append("BEANTRAGT, wartet auf Freigabe")
        if s["test"]:
            notes.append("TESTANGEBOT")
        if s["kind_unklar"]:
            notes.append("ART UNKLAR, bitte prüfen")
        lines += ["", "# " + " | ".join(notes), "[[subscription]]", f'name = "{s["name"]}"', f'id = "{s["id"]}"',
                  f'kind = "{s["kind"]}"', f'enabled = {str(s["enabled"]).lower()}']
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")

    tomllib.loads(OUT.read_text(encoding="utf-8"))  # Vorschlag muss gültig sein
    act = sum(s["enabled"] for s in new)
    print(f"{len(created)} Abos im Protokoll, {len(existing)} schon in config.toml, {len(new)} neu "
          f"({act} aktiv, {len(new) - act} beantragt).")
    print(f"Vorschlag: {OUT.relative_to(BASE)}\n")
    print(f"{'Name':<34} {'Art':<8} {'aktiv':<6} Angebot")
    for s in new:
        flag = (" [TEST]" if s["test"] else "") + (" [ART?]" if s["kind_unklar"] else "")
        print(f"{s['name']:<34} {s['kind']:<8} {'ja' if s['enabled'] else 'nein':<6} {s['offer']}{flag}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
