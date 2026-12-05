"""Tests für etl/transform/build_gold.py (künstliche Silver-Daten, je Regel ein Ladepunkt).

    .venv\\Scripts\\python etl\\tests\\test_gold.py          # build_gold.py
    .venv\\Scripts\\python etl\\tests\\test_gold.py --dbt    # dieselben Regeln mit build_gold_dbt.py
"""
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import duckdb
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "transform"))
import build_gold as bg  # noqa: E402

DBT = "--dbt" in sys.argv
REF = Path(__file__).resolve().parents[1] / "ref"
RUNNER = Path(__file__).resolve().parents[1] / "transform" / "build_gold_dbt.py"
from schemas import DIM_LADEPUNKT, DIM_STANDORT, DIM_STATION, GESAMTSTAENDE, PREISE, STATUS_EVENTS, table  # noqa: E402


def U(day, hh, mm=0, ss=0):
    """UTC-Zeit am 29. (day=29) oder 30.11.2026."""
    return datetime(2026, 11, day, hh, mm, ss, tzinfo=timezone.utc)


ABOSTART = U(29, 12, 22)
STAND = U(30, 10)
CONFIG = """
[[subscription]]
name = "op_dyn"
id = "1"
kind = "dynamic"
[[subscription]]
name = "op_stat"
id = "2"
kind = "static"
[[subscription]]
name = "agg_dyn"
id = "3"
kind = "dynamic"
aggregator = true
[[subscription]]
name = "agg_stat"
id = "4"
kind = "static"
aggregator = true
[[subscription]]
name = "gap_dyn"
id = "5"
kind = "dynamic"
[[subscription]]
name = "gap_stat"
id = "6"
kind = "static"
"""

# Ladepunkte: (betreiber, point_id, evse_id, kW)
POINTS = [("op", "A", "DE*OPR*E1", 11), ("op", "B", "DE*OPR*E2", 150), ("op", "C", "DE*OPR*E3", 350),
          ("op", "D", "DE*OPR*E4", 50), ("op", "E", "DE*OPR*E5", 300), ("agg", "A2", "de*opr*e1", 11),
          ("gap", "G", "DE*GAP*E1", 22)]
# gemeldete Betreibernamen je Quelle (Standort); Korrekturregel für die ID DE*GAP
NAMEN = {"op": "Operator  GmbH", "agg": "Sammel AG", "gap": "gap ort 1"}
KORREKTUR = """betreiber_id,name_muster,betreiber_name,hinweis
,Operator%,{owner},Test: ohne owner_name übersprungen
DE*GAP,,{owner},Test: gemeldeter owner_name (nur dbt-Weg)
DE*GAP,,Gap ({id}),Test
"""

# Statusmeldungen: (betreiber, point_id, status, last_updated, fetched_utc oder None = lu + 1 min)
EVENTS = [
    ("op", "A", "available", U(29, 11), U(29, 12, 23)),       # Anfangszustand vor Abostart
    ("op", "A", "charging", U(29, 14), None),
    ("op", "A", "available", U(29, 14, 0, 30), None),        # 30-s-Unterbrechung -> überbrücken
    ("op", "A", "charging", U(29, 14, 1), None),
    ("op", "A", "available", U(29, 14, 45), None),
    ("op", "A", "charging", U(30, 9, 59), STAND),            # setzt den Stand, läuft noch
    ("op", "B", "occupied", U(29, 15), None),
    ("op", "B", "available", U(29, 15, 1), None),            # 1 min -> zu kurz
    ("op", "C", "charging", U(29, 10, 22), U(29, 12, 25)),   # lädt schon vor Abostart
    ("op", "C", "available", U(29, 13, 22), None),
    ("op", "D", "charging", U(29, 19), None),                # läuft noch
    ("op", "D", "available", U(30, 10, 0, 2), STAND),        # Uhr des Betreibers 2 s vor dem Stand -> nächster Lauf
    ("op", "E", "charging", U(29, 22, 30), None),            # 23:30 Ortszeit ...
    ("op", "E", "available", U(29, 23, 30), None),           # ... bis 00:30 -> über Mitternacht
    ("agg", "A2", "charging", U(29, 14), None),              # Dublette von A beim Sammelanbieter
    ("agg", "A2", "available", U(29, 14, 45), None),
    ("gap", "G", "charging", U(29, 13, 30), None),
    ("gap", "G", "available", U(29, 17), None),              # Abruflücke 14-16 Uhr dazwischen
]


def make_fixture(root: Path):
    silver, abrufe = root / "silver", root / "abrufe"
    rows = []
    for b, pid, status, lu, fetched in EVENTS:
        rows.append({"sub": f"{b}_dyn", "betreiber": b, "fetched_utc": fetched or lu + timedelta(minutes=1),
                     "source_file": "x", "publication_time": lu, "site_id": f"S{pid}", "station_id": f"T{pid}",
                     "point_id": pid, "status": status, "status_kategorie": bg_kat(status), "last_updated": lu})
    by_day = {}
    for r in rows:
        by_day.setdefault(r["last_updated"].date(), []).append(r)
    for d, rs in by_day.items():
        p = silver / "status_events" / f"datum={d.isoformat()}"
        p.mkdir(parents=True)
        pq.write_table(table(rs, STATUS_EVENTS), p / "part-20261130T100000-000001.parquet")

    t_stat = U(29, 3)
    base = lambda b: {"sub": f"{b}_stat", "betreiber": b, "fetched_utc": t_stat, "source_file": "x",
                      "gueltig_von": t_stat, "gueltig_bis": None, "hash": "h"}
    pq.write_table(table([{**base(b), "site_id": f"S{p}", "station_id": f"T{p}", "point_id": p, "evse_id": e,
                           "current_type": "ac" if kw <= 22 else "dc", "max_power_kw": float(kw),
                           "connectors": "iec62196T2" if kw <= 22 else "iec62196T2COMBO"} for b, p, e, kw in POINTS],
                         DIM_LADEPUNKT), silver / "dim_ladepunkt.parquet")
    pq.write_table(table([{**base(b), "site_id": f"S{p}", "station_id": f"T{p}"} for b, p, e, kw in POINTS], DIM_STATION),
                   silver / "dim_station.parquet")
    pq.write_table(table([{**base(b), "site_id": f"S{p}", "operator_name": NAMEN[b], "lat": 52.52, "lon": 13.40,
                           "postcode": "10115", "city": "Berlin", "owner_name": " Gap  Stadtwerke GmbH" if b == "gap" else None,
                           "site_name": "Parkplatz nur für Mitarbeiter" if p == "G" else f"Ladepark {p}"}
                          for b, p, e, kw in POINTS], DIM_STANDORT),
                   silver / "dim_standort.parquet")
    pr = lambda pid, typ, val, **kw: {"sub": "op_stat", "betreiber": "op", "fetched_utc": t_stat, "source_file": "x",
                                      "quelle": "stat", "point_id": pid, "price_type": typ, "value": val,
                                      "gueltig_ab": t_stat, **kw}
    (silver / "preise").mkdir()
    pq.write_table(table([
        pr("A", "pricePerKWh", 0.59), pr("A", "pricePerMinute", 0.10, from_minute=240),
        pr("B", "pricePerKWh", 0.40, time_from="09:00:00+01:00", time_to="22:00:00+01:00"),
        pr("B", "pricePerKWh", 0.30, time_from="22:00:00+01:00", time_to="09:00:00+01:00"),
        # Blockiergebühr nur im Hinweistext (SCHEMA.md 4.7): C Minute aus dem Text, D ab Ladeende, E ohne Laden
        pr("C", "pricePerMinute", 0.10, price_note="Der Minutenpreis wird erst nach 240 Minuten erhoben"),
        pr("D", "pricePerMinute", 0.05, from_minute=0, price_note="Blockiergebühr 0,05€/min (max 12€). Gilt erst nach "
           "Ende des Ladevorgangs: ab 0min nach Ladeende, nicht ab Ladebeginn."),
        pr("E", "pricePerMinute", 0.02),
        pr("E", "pricePerMinute", 0.08, price_note="Parkgebühr je Minute, in der das Fahrzeug nicht lädt."),
    ], PREISE), silver / "preise" / "stat-20261129T030000.parquet")
    # A: gleicher Preis neu veröffentlicht (nur valid_from verschoben) -> keine Änderung; 5 Uhr: echte Änderung
    pq.write_table(table([pr("A", "pricePerKWh", 0.59, gueltig_ab=U(30, 3), valid_from=U(30, 3)),
                          pr("A", "pricePerMinute", 0.10, from_minute=240, gueltig_ab=U(30, 3), valid_from=U(30, 3))],
                         PREISE), silver / "preise" / "stat-20261130T030000.parquet")
    pq.write_table(table([pr("A", "pricePerKWh", 0.65, gueltig_ab=U(30, 5)),
                          pr("A", "pricePerMinute", 0.10, from_minute=240, gueltig_ab=U(30, 5))],
                         PREISE), silver / "preise" / "stat-20261130T050000.parquet")

    # Gesamtstände (SCHEMA.md 4.11): op alle 5-6 h vollständig, agg nur teilweise, gap einmal vollständig
    gs = lambda b, t, voll, k=0: {"sub": f"{b}_dyn", "betreiber": b, "fetched_utc": t, "source_file": "x",
                                  "container": True, "protokoll": "snapshotPull", "n_lp": 10 if voll else 1,
                                  "n_bekannt": 10, "vollstaendig": voll, "n_korrektur": k, "n_nicht_gemeldet": 0}
    (silver / "gesamtstaende").mkdir()
    pq.write_table(table([gs("op", U(29, 13), True), gs("op", U(29, 18), True, 2), gs("op", U(30, 0), True),
                          gs("op", U(30, 5), True, 1), gs("agg", U(29, 15), False), gs("agg", U(30, 2), False),
                          gs("gap", U(29, 14), True)], GESAMTSTAENDE),
                   silver / "gesamtstaende" / "dyn-1.parquet")

    abrufe.mkdir()
    lines = ["ts_utc,name,http,bytes,ms,file,error"]
    t = ABOSTART
    while t <= STAND:
        for abo in ("op_dyn", "agg_dyn", "gap_dyn"):
            if abo == "gap_dyn" and U(29, 14) < t < U(29, 16):
                continue
            lines.append(f"{t.isoformat()},{abo},200,10,100,f,")
        t += timedelta(minutes=5)
    lines.append(f'{U(29, 13).isoformat()},op_dyn,,0,30000,,"ReadTimeout: x, y"')
    (abrufe / "polls.csv").write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    (root / "config.toml").write_text(CONFIG, encoding="utf-8")
    (root / "korrektur.csv").write_text(KORREKTUR, encoding="utf-8")
    return silver, abrufe


def bg_kat(status):
    return {"available": "frei", "charging": "belegt", "occupied": "belegt"}.get(status, "unbekannt")


def build(root: Path, gold: Path, rebuild=True, tage=3):
    silver, abrufe = root / "silver", root / "abrufe"
    if DBT:
        ref = root / "ref"  # eigene Korrekturregel, NUTS-Dateien aus etl/ref
        if not ref.exists():
            ref.mkdir()
            for f in ("nuts3_de.csv", "nuts3_de_kanten.parquet"):
                shutil.copy(REF / f, ref / f)
            shutil.copy(root / "korrektur.csv", ref / "betreiber_korrektur.csv")
        args = [sys.executable, "-X", "utf8", str(RUNNER), "--gold", str(gold), "--arbeit", str(root / "dbt" / "gold.duckdb"),
                "--silver", str(silver), "--abrufe", str(abrufe), "--config", str(root / "config.toml"),
                "--ref", str(ref), "--tage", str(tage)] + (["--rebuild"] if rebuild else [])
        r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]
        return
    bg.Gold(silver, abrufe, gold, root / "config.toml", log=lambda m: None, korrektur=root / "korrektur.csv").run(rebuild=rebuild, tage=tage)


def rows(gold: Path, t: str, where="true", order="quelle, point_id"):
    """Zeilen als dicts; Zeitstempel als UTC ohne Zeitzone (Windows-Python hat keine Zeitzonen-Datenbank)."""
    c = duckdb.connect()
    c.execute("SET TimeZone = 'UTC'")
    src = f"read_parquet('{(gold / t).as_posix()}')"
    cols = [f'"{n}"::TIMESTAMP "{n}"' if ty == "TIMESTAMP WITH TIME ZONE" else f'"{n}"'
            for n, ty, *_ in c.execute(f"DESCRIBE SELECT * FROM {src}").fetchall()]
    cur = c.execute(f"SELECT {', '.join(cols)} FROM {src} WHERE {where} ORDER BY {order}")
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def run_all():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        make_fixture(root)
        gold = root / "gold"
        build(root, gold)
        lv = {r["point_id"]: r for r in rows(gold, "fct_ladevorgang/*/*.parquet")}

        # Überbrückung: A lädt 14:00-14:45 mit 30-s-Unterbrechung -> ein Vorgang
        a = [r for r in rows(gold, "fct_ladevorgang/*/*.parquet", "point_id = 'A'", "beginn")]
        assert len(a) == 2 and a[0]["dauer_min"] == 45 and a[0]["n_ueberbrueckt"] == 1 and a[0]["plausibel"]
        assert a[1]["laeuft"] and a[1]["grund"] == "laeuft"  # 30.11. 9:59, noch offen
        # Preis zum Beginn, Blockiergebühr getrennt
        assert (a[0]["kwh_preis"], a[0]["blockier_preis"], a[0]["blockier_ab_min"]) == (0.59, 0.10, 240)
        print("ok   Überbrückung, Preis, Blockiergebühr")

        assert lv["B"]["grund"] == "zu_kurz" and not lv["B"]["plausibel"]
        assert lv["B"]["kwh_preis"] == 0.40 and lv["B"]["tageszeitabhaengig"]  # 16 Uhr Ortszeit -> Tagpreis
        print("ok   zu kurz, Tageszeitpreis")

        c = lv["C"]
        assert c["beginn_vor_abostart"] and c["dauer_min"] == 180 and c["plausibel"] and str(c["datum"]) == "2026-11-29"
        print("ok   Beginn vor Abostart: echte Dauer")

        assert lv["D"]["laeuft"] and lv["D"]["ende"] is None and lv["D"]["grund"] == "laeuft"
        d_iv = rows(gold, "fct_status_intervall/*/*.parquet", "point_id = 'D' AND datum = DATE '2026-11-30'", "von")
        assert [(r["status"], r["bis"], r["letztes"], r["offen"]) for r in d_iv] == [
            ("charging", STAND.replace(tzinfo=None), True, True)]  # Meldung nach dem Stand zählt noch nicht
        print("ok   laufender Vorgang, Meldung nach dem Stand")

        e = lv["E"]
        assert e["dauer_min"] == 60 and str(e["datum"]) == "2026-11-29" and e["plausibel"]
        e_iv = rows(gold, "fct_status_intervall/*/*.parquet", "point_id = 'E' AND status = 'charging'", "von")
        assert len(e_iv) == 2 and e_iv[0]["bis"] == e_iv[1]["von"] == U(29, 23).replace(tzinfo=None)  # an Mitternacht geteilt
        print("ok   über Mitternacht")

        assert lv["G"]["grund"] == "luecke" and lv["G"]["luecke_s"] > 0
        lu = rows(gold, "fct_abruf_luecke.parquet", order="von")
        assert len(lu) == 1 and lu[0]["quelle"] == "gap"
        print("ok   Abruflücke")

        # Dubletten: eine Zeile je EVSE-ID, Betreiber vor Sammelanbieter, Statusquelle = Betreiber
        m = rows(gold, "dim_ladepunkt.parquet", order="master_id")
        assert len(m) == 6 and next(r for r in m if r["master_id"] == "DEOPRE1")["quelle"] == "op"
        z = {r["point_id"]: r for r in rows(gold, "map_ladepunkt_zuordnung.parquet")}
        assert z["A"]["ist_statusquelle"] and not z["A2"]["ist_statusquelle"] and z["A2"]["master_id"] == "DEOPRE1"
        assert lv["A2"]["ist_statusquelle"] is False and a[0]["ist_statusquelle"]
        assert all(r["bundesland"] == "Berlin" and r["kreis_id"] == "DE300" for r in m)
        print("ok   Dubletten, Statusquelle, Bundesland")

        kat = {r["point_id"]: r["ladepunkt_kategorie"] for r in m}
        assert kat == {"A": "Normalladepunkt (bis 22 kW)", "B": "HPC 150-299 kW", "C": "HPC ab 350 kW",
                       "D": "Schnellladepunkt (über 22 bis 149 kW)", "E": "HPC 300-349 kW",
                       "G": "Normalladepunkt (bis 22 kW)"}
        for t in ("fct_ladevorgang/*/*.parquet", "fct_status_intervall/*/*.parquet", "agg_tag_ladepunkt/*/*.parquet",
                  "agg_monat_ladepunkt/*/*.parquet", "agg_bestand_monat.parquet", "agg_preis_monat.parquet",
                  "map_ladepunkt_zuordnung.parquet"):
            assert all(r["ladepunkt_kategorie"] for r in rows(gold, t, order="1")), t
        print("ok   Ladepunkt-Kategorie in allen Tabellen")

        # Betreiber: ID aus der EVSE-ID, Name in häufigster Schreibweise bzw. aus der Korrekturregel;
        # die Dublette beim Sammelanbieter bekommt den Betreiber des realen Ladepunkts
        bt = {r["point_id"]: (r["betreiber_id"], r["betreiber_name"]) for r in m}
        g_name = "Gap Stadtwerke GmbH" if DBT else "Gap (DE*GAP)"  # {owner}-Regel nur im dbt-Weg
        assert bt["A"] == ("DE*OPR", "Operator  GmbH".replace("  ", " ")) and bt["G"] == ("DE*GAP", g_name)
        assert next(r for r in m if r["point_id"] == "G")["betreiber_name_quelle"] == "korrektur"
        assert z["A2"]["betreiber_name"] == "Operator GmbH" and lv["A2"]["betreiber_name"] == "Operator GmbH"
        for t in ("fct_ladevorgang/*/*.parquet", "fct_status_intervall/*/*.parquet", "agg_tag_ladepunkt/*/*.parquet",
                  "agg_monat_ladepunkt/*/*.parquet", "agg_bestand_monat.parquet", "agg_preis_monat.parquet"):
            assert all(r["betreiber_id"] and r["betreiber_name"] and r["quelle"] for r in rows(gold, t, order="1")), t
        bs = {r["betreiber_name"]: r for r in rows(gold, "dim_betreiber.parquet", order="1")}
        assert bs["Operator GmbH"]["ladepunkte_gemeldet"] == 5 and bs[g_name]["betreiber_ids"] == "DE*GAP"
        print("ok   Betreiber in allen Tabellen, Korrekturregel")

        # Tageswerte: A am 29.11. (ab 13:22 Ortszeit erfasst): 1 Vorgang; Abdeckung < 100 %, 30.11. offen
        t = {(str(r["datum"]), r["point_id"]): r for r in rows(gold, "agg_tag_ladepunkt/*/*.parquet")}
        ta = t[("2026-11-29", "A")]
        assert ta["n_ladevorgaenge"] == 1 and ta["tag_abgeschlossen"] and 40 < ta["abdeckung_pct"] < 45
        assert not t[("2026-11-30", "A")]["tag_abgeschlossen"] and t[("2026-11-30", "A")]["abdeckung_pct"] == 100
        mo = {r["point_id"]: r for r in rows(gold, "agg_monat_ladepunkt/*/*.parquet")}
        assert mo["A"]["n_ladevorgaenge"] == 1 and mo["E"]["n_ladevorgaenge"] == 1
        print("ok   Tag- und Monatswerte")

        b = rows(gold, "agg_bestand_monat.parquet", order="ladepunkt_kategorie")
        assert sum(r["ladepunkte"] for r in b) == 6 and sum(r["dc"] for r in b) == 4
        p = {(r["quelle"], r["ladepunkt_kategorie"]): r for r in rows(gold, "agg_preis_monat.parquet", order="1")}
        assert p[("op", "Normalladepunkt (bis 22 kW)")]["kwh_median"] == 0.65  # Stichtag = Stand, nach der Änderung
        assert p[("op", "Normalladepunkt (bis 22 kW)")]["preisaenderungen"] == 1
        assert p[("op", "HPC 150-299 kW")]["kwh_median"] == 0.40  # Stichtag 12 Uhr -> Tagpreis
        print("ok   bestand_monat, preis_monat")

        if DBT:
            # Preisverlauf: A zwei Abschnitte (Neuveröffentlichung ohne Änderung zählt nicht), B einer
            fp = rows(gold, "fct_preis.parquet", order="master_id, nr")
            pa_ = [(r["nr"], r["gueltig_von"], r["gueltig_bis"], r["kwh_preis"], r["ist_aenderung"])
                   for r in fp if r["master_id"] == "DEOPRE1"]
            u = lambda d, h: U(d, h).replace(tzinfo=None)
            assert pa_ == [(1, u(29, 3), u(30, 5), 0.59, False), (2, u(30, 5), None, 0.65, True)], pa_
            fb = [r for r in fp if r["master_id"] == "DEOPRE2"]
            assert len(fb) == 1 and fb[0]["kwh_preis"] == 0.40 and fb[0]["tageszeitabhaengig"]
            assert next(r for r in fp if r["master_id"] == "DEOPRE1")["quelle"] == "op"
            print("ok   fct_preis: Abschnitte nur bei echter Änderung")

            # Blockiergebühr aus dem Hinweistext: Minute, Bezug Ladeende / ohne Laden
            bz = {r["master_id"]: (r["minuten_preis"], r["blockier_preis"], r["blockier_ab_min"], r["blockier_bezug"])
                  for r in fp}
            assert bz["DEOPRE1"] == (None, 0.10, 240, "Ladebeginn"), bz
            assert bz["DEOPRE3"] == (None, 0.10, 240, "Ladebeginn"), bz
            assert bz["DEOPRE4"] == (None, 0.05, 0, "Ladeende"), bz
            assert bz["DEOPRE5"] == (0.02, 0.08, 0, "ohne Laden"), bz
            assert (lv["C"]["blockier_preis"], lv["C"]["blockier_ab_min"], lv["C"]["blockier_bezug"]) == (0.10, 240, "Ladebeginn")
            assert p[("op", "HPC 300-349 kW")]["blockier_bezug"] == "ohne Laden"
            print("ok   Blockiergebühr aus Hinweistext")

            # Feed-Qualität aus den Gesamtständen: Fenster ab 29.11. 13 Uhr bis Stand 30.11. 10 Uhr (21 h)
            ab = {r["quelle"]: r for r in rows(gold, "dim_abo.parquet", order="quelle")}
            o = ab["op"]
            assert (o["gesamtstand_bewertung"], o["gesamtstand_max_abstand_h"], o["gesamtstand_je_tag"],
                    o["gesamtstand_korrekturen"]) == ("ok", 6.0, 4.6, 3), o
            assert ab["agg"]["gesamtstand_bewertung"] == "falsch gekennzeichnet" and ab["agg"]["gesamtstand_teilweise"] == 2
            assert ab["gap"]["gesamtstand_bewertung"] == "zu selten" and ab["gap"]["gesamtstand_max_abstand_h"] == 20.0
            print("ok   Gesamtstände in dim_abo")

            # Zugangshinweis aus dem Standortnamen, in Stammdaten und Ladepunkt-Tabellen
            zh = {r["point_id"]: r["zugang_hinweis"] for r in m}
            assert zh["G"] == "privat / Mitarbeiter" and zh["A"] is None, zh
            for t in ("fct_ladevorgang/*/*.parquet", "fct_status_intervall/*/*.parquet", "agg_tag_ladepunkt/*/*.parquet",
                      "agg_monat_ladepunkt/*/*.parquet"):
                g = rows(gold, t, "point_id = 'G'", order="1")
                assert g and all(r["zugang_hinweis"] == "privat / Mitarbeiter" for r in g), t
            assert any(r["zugang_hinweis"] for r in rows(gold, "agg_bestand_monat.parquet", order="1"))
            assert "usage_type" not in m[0]
            print("ok   Zugangshinweis, usage_type entfernt")

            # aktueller Status in dim_ladepunkt: D lädt seit 29.11. 19 Uhr (Meldung nach dem Stand zählt nicht),
            # G zuletzt frei; die Dublette A2 hat keinen eigenen Eintrag
            st = {r["point_id"]: (r["status_aktuell"], r["status_kategorie"], r["status_seit"]) for r in m}
            assert st["D"] == ("charging", "belegt", U(29, 19).replace(tzinfo=None)), st["D"]
            assert st["G"][:2] == ("available", "frei") and st["C"][:2] == ("available", "frei"), st
            print("ok   aktueller Status in dim_ladepunkt")

        # Laufender Betrieb (nur letzte Tage) liefert dasselbe wie der Neuaufbau
        key = {"fct_ladevorgang": "quelle, point_id, beginn", "fct_status_intervall": "quelle, point_id, von",
               "agg_tag_ladepunkt": "quelle, point_id, datum"}
        snap = {t: rows(gold, f"{t}/*/*.parquet", order=o) for t, o in key.items()}
        build(root, gold, rebuild=False, tage=1)
        build(root, gold, rebuild=False, tage=3)
        for t, before in snap.items():
            now = rows(gold, f"{t}/*/*.parquet", order=key[t])
            assert now == before, (t, [(x, y) for x, y in zip(before, now) if x != y][:2], len(before), len(now))
        if not DBT:  # dbt: fehlende Tage erkennt der Lauf an der Arbeits-DB, nicht an den Gold-Dateien
            shutil.rmtree(gold / "fct_ladevorgang" / "datum=2026-11-30")  # fehlender Tag wird nachgerechnet
            build(root, gold, rebuild=False, tage=1)
            assert rows(gold, "fct_ladevorgang/*/*.parquet", order=key["fct_ladevorgang"]) == snap["fct_ladevorgang"]
        print("ok   inkrementell = Neuaufbau")


if __name__ == "__main__":
    run_all()
