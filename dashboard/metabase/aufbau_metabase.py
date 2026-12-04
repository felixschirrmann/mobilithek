"""Metabase-Entwurf für View A (v_ladepunkt) per API anlegen.

    python3 aufbau_metabase.py

Läuft auf der VM gegen die lokale Metabase-Instanz (http://127.0.0.1:3001). Beim ersten Lauf wird das Admin-Konto
angelegt; Zugangsdaten stehen danach in ~/metabase-test/admin.txt (nur für den Eigentümer lesbar). Weitere Läufe
legen Datenbank, Fragen und Dashboard neu an (vorhandene gleichen Namens werden vorher archiviert bzw. gelöscht).
"""
from __future__ import annotations

import json
import secrets
import time
import urllib.request
import uuid
from pathlib import Path

URL = "http://127.0.0.1:3001"
ZUGANG = Path.home() / "metabase-test" / "admin.txt"
DB_DATEI = str(Path.home() / "mobilithek" / "db" / "dashboard.duckdb")
DB_NAME = "mobilithek"
DASH_NAME = "Ladepunkte"

FARBE = {"NLP": "#4E79A7", "SLP": "#F28E2B", "HPC": "#E15759", "ohne Leistungsangabe": "#BAB0AC", "Gesamt": "#3B4A5A"}

session = None


def api(methode: str, pfad: str, daten=None):
    kopf = {"Content-Type": "application/json"}
    if session:
        kopf["X-Metabase-Session"] = session
    body = json.dumps(daten).encode() if daten is not None else None
    req = urllib.request.Request(URL + pfad, data=body, headers=kopf, method=methode)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            text = r.read().decode()
            return json.loads(text) if text else None
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{methode} {pfad}: {e.code} {e.read().decode()[:500]}") from None


def anmelden() -> None:
    global session
    props = api("GET", "/api/session/properties")
    if props.get("setup-token") and not props.get("has-user-setup"):
        passwort = secrets.token_urlsafe(16)
        ZUGANG.write_text(f"E-Mail: admin@example.com\nPasswort: {passwort}\n")
        ZUGANG.chmod(0o600)
        r = api("POST", "/api/setup", {
            "token": props["setup-token"],
            "user": {"email": "admin@example.com", "password": passwort, "first_name": "Admin", "last_name": "Test",
                     "site_name": "Mobilithek"},
            "prefs": {"site_name": "Mobilithek", "site_locale": "de", "allow_tracking": False},
        })
        session = r["id"]
        print("Admin-Konto angelegt, Zugang in", ZUGANG)
        return
    zeilen = dict(z.split(": ", 1) for z in ZUGANG.read_text().splitlines() if ": " in z)
    session = api("POST", "/api/session", {"username": zeilen["E-Mail"], "password": zeilen["Passwort"]})["id"]


def datenbank() -> int:
    for db in api("GET", "/api/database")["data"]:
        if db["name"] == DB_NAME:
            return db["id"]
    db = api("POST", "/api/database", {
        "engine": "duckdb", "name": DB_NAME, "is_full_sync": True,
        "details": {"database_file": DB_DATEI, "read_only": True, "old_implicit_casting": True},
    })
    for _ in range(60):  # Synchronisierung abwarten
        time.sleep(2)
        if api("GET", f"/api/database/{db['id']}").get("initial_sync_status") == "complete":
            break
    print("Datenbank angelegt:", db["id"])
    return db["id"]


def variable(name: str, anzeige: str, standard: str) -> dict:
    return {"id": str(uuid.uuid4()), "name": name, "display-name": anzeige, "type": "text",
            "default": standard, "required": True}


VARIABLEN = {
    "ladepunktart": ("Ladepunktart", "Gesamt", ["Gesamt", "NLP", "SLP", "HPC"]),
    "kennzahl": ("Kennzahl", "Anzahl", ["Anzahl", "Ladeleistung"]),
    "metrik": ("Metrik", "absolut", ["absolut", "anteilig"]),
}


def frage(db_id: int, name: str, sql: str, anzeige: str, einstellungen: dict) -> int:
    tags = {v: variable(v, VARIABLEN[v][0], VARIABLEN[v][1]) for v in VARIABLEN if "{{" + v + "}}" in sql}
    karte = api("POST", "/api/card", {
        "name": name, "display": anzeige, "visualization_settings": einstellungen, "collection_id": None,
        "dataset_query": {"type": "native", "database": db_id, "native": {"query": sql, "template-tags": tags}},
    })
    return karte["id"], list(tags)


def aufraeumen() -> None:
    for d in api("GET", "/api/dashboard/"):
        if d["name"] == DASH_NAME:
            api("DELETE", f"/api/dashboard/{d['id']}")
    for k in api("GET", "/api/card"):
        if k["name"].startswith("LP · "):
            api("DELETE", f"/api/card/{k['id']}")


BASIS = "FROM v_ladepunkt WHERE zeitraum = 'Tag' AND ladepunktart = 'Gesamt' AND metrik = 'absolut'"

RING_SQL = """WITH s AS (
    SELECT ladepunktart, wert, ladepunktart_sort FROM v_ladepunkt
    WHERE zeitraum = 'Gesamt' AND kennzahl = {{kennzahl}} AND metrik = 'absolut' AND statistik = 'Summe'
), r AS (
    SELECT ladepunktart AS art, wert, ladepunktart_sort AS sort FROM s WHERE ladepunktart <> 'Gesamt'
    UNION ALL
    SELECT 'ohne Leistungsangabe', max(wert) FILTER (ladepunktart = 'Gesamt') - sum(wert) FILTER (ladepunktart <> 'Gesamt'), 9
    FROM s HAVING max(wert) FILTER (ladepunktart = 'Gesamt') - sum(wert) FILTER (ladepunktart <> 'Gesamt') > 0.5
)
SELECT art AS "Ladepunktart",
       CASE WHEN {{metrik}} = 'anteilig' THEN round(100.0 * wert / sum(wert) OVER (), 1)
            WHEN {{kennzahl}} = 'Ladeleistung' THEN round(wert / 1000)
            ELSE wert END AS "Wert"
FROM r ORDER BY sort"""

VERLAUF_SQL = """SELECT datum AS "Tag", wert AS "Wert"
FROM v_ladepunkt
WHERE zeitraum = 'Tag' AND ladepunktart = {{ladepunktart}} AND kennzahl = {{kennzahl}}
  AND metrik = {{metrik}} AND statistik = 'Summe'
ORDER BY datum"""


def einstellungen() -> None:
    # deutsches Zahlenformat: Dezimalkomma, Punkt als Tausendertrenner
    api("PUT", "/api/setting/custom-formatting", {"value": {"type/Number": {"number_separators": ",."}}})


def main() -> None:
    anmelden()
    einstellungen()
    db_id = datenbank()
    aufraeumen()

    def trend(name, sql, dezimal):
        return frage(db_id, "LP · " + name, sql, "smartscalar", {
            "card.title": name, "scalar.decimals": dezimal, "scalar.switch_positive_negative": False})

    karten = {
        "stand": frage(db_id, "LP · Stand der Daten",
                       "SELECT strftime(max(datum), '%d.%m.%Y') AS \"Stand\" FROM v_ladepunkt WHERE zeitraum = 'Tag'",
                       "scalar", {"card.title": "Stand der Daten"}),
        "anzahl": trend("Ladepunkte", f'SELECT datum AS "Tag", wert AS "Ladepunkte" {BASIS} AND kennzahl = \'Anzahl\' AND statistik = \'Summe\' ORDER BY datum', 0),
        "leistung": trend("Ladeleistung (GW)", f'SELECT datum AS "Tag", wert / 1e6 AS "GW" {BASIS} AND kennzahl = \'Ladeleistung\' AND statistik = \'Summe\' ORDER BY datum', 2),
        "mittel": trend("Ø Ladeleistung je Ladepunkt (kW)", f'SELECT datum AS "Tag", wert AS "kW" {BASIS} AND kennzahl = \'Ladeleistung\' AND statistik = \'Mittel je Ladepunkt\' ORDER BY datum', 1),
        "median": trend("Median Ladeleistung je Ladepunkt (kW)", f'SELECT datum AS "Tag", wert AS "kW" {BASIS} AND kennzahl = \'Ladeleistung\' AND statistik = \'Median je Ladepunkt\' ORDER BY datum', 1),
        "ring": frage(db_id, "LP · Aufteilung nach Ladepunktart", RING_SQL, "pie", {
            "card.title": "Aufteilung nach Ladepunktart",
            "pie.dimension": ["Ladepunktart"], "pie.metric": "Wert",
            "pie.show_total": True, "pie.show_legend": True, "pie.percent_visibility": "inside",
            "pie.colors": {k: v for k, v in FARBE.items() if k != "Gesamt"},
            "pie.sort_rows": False,
        }),
        "verlauf": frage(db_id, "LP · Verlauf je Tag", VERLAUF_SQL, "line", {
            "card.title": "Verlauf je Tag",
            "graph.dimensions": ["Tag"], "graph.metrics": ["Wert"],
            "graph.show_values": False, "graph.x_axis.title_text": "", "graph.y_axis.title_text": "",
            "series_settings": {"Wert": {"color": FARBE["Gesamt"], "line.interpolate": "cardinal",
                                         "line.marker_enabled": True}},
        }),
    }

    parameter = [{
        "id": f"p_{v}", "name": anzeige, "slug": v, "type": "string/=", "sectionId": "string",
        "default": [standard], "required": True, "isMultiSelect": False,
        "values_query_type": "list", "values_source_type": "static-list",
        "values_source_config": {"values": werte},
    } for v, (anzeige, standard, werte) in VARIABLEN.items()]

    dash = api("POST", "/api/dashboard", {"name": DASH_NAME, "collection_id": None,
                                          "description": "Bestand an Ladepunkten (View v_ladepunkt)"})

    def platz(n, schluessel, row, col, sx, sy, hintergrund=True):
        cid, tags = karten[schluessel]
        return {"id": -n, "card_id": cid, "row": row, "col": col, "size_x": sx, "size_y": sy,
                "visualization_settings": {} if hintergrund else {"dashcard.background": False},
                "parameter_mappings": [{"parameter_id": f"p_{t}", "card_id": cid,
                                        "target": ["variable", ["template-tag", t]]} for t in tags]}

    def virtuell(n, anzeige, text, row, col, sx, sy, filter_ids=None):
        karte = {"id": -n, "card_id": None, "row": row, "col": col, "size_x": sx, "size_y": sy,
                 "parameter_mappings": [],
                 "visualization_settings": {"virtual_card": {"name": None, "display": anzeige,
                                                             "visualization_settings": {}, "dataset_query": {},
                                                             "archived": False},
                                            "text": text, "dashcard.background": False}}
        if filter_ids:
            karte["inline_parameters"] = filter_ids  # Filter in der Karte statt in der Leiste oben
        return karte

    kopf_text = ("## Ladeinfrastruktur Deutschland\n"
                 "Bestand an Ladepunkten aus der Mobilithek, täglich aktualisiert. "
                 "NLP bis 22 kW · SLP über 22 bis 149 kW · HPC ab 150 kW · "
                 "Ladepunkte ohne Leistungsangabe zählen nur in Gesamt.")
    # Aufbau wie die Evidence-Seite: Kopf, Kennzahlen ohne Hintergrund, Filterkasten, Ring und Verlauf
    dashcards = [
        virtuell(100, "text", kopf_text, 0, 0, 18, 2),
        platz(1, "stand", 0, 18, 6, 2, hintergrund=False),
        platz(2, "anzahl", 2, 0, 6, 3, hintergrund=False),
        platz(3, "leistung", 2, 6, 6, 3, hintergrund=False),
        platz(4, "mittel", 2, 12, 6, 3, hintergrund=False),
        platz(5, "median", 2, 18, 6, 3, hintergrund=False),
        virtuell(101, "heading", "Filter", 5, 0, 24, 1, [f"p_{v}" for v in VARIABLEN]),
        platz(6, "ring", 6, 0, 10, 7),
        platz(7, "verlauf", 6, 10, 14, 7),
    ]
    api("PUT", f"/api/dashboard/{dash['id']}", {"parameters": parameter, "dashcards": dashcards, "width": "full",
                                                 "auto_apply_filters": True})
    print(f"Dashboard angelegt: {URL}/dashboard/{dash['id']}")


if __name__ == "__main__":
    main()
