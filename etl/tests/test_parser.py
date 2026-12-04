"""Tests für etl/transform (künstliche DATEX-II-Pakete im Aufbau echter Betreiber).

    .venv\\Scripts\\python etl\\tests\\test_parser.py
"""
import copy
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "transform"))
import common as c  # noqa: E402
import parse_dyn as pd  # noqa: E402
import parse_stat as ps  # noqa: E402
from schemas import DIM_LADEPUNKT, DIM_STATION  # noqa: E402

T0 = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


def dyn_doc(status="charging", lu="2026-11-29T12:08:52.790Z", price=0.85, rate_id="rate-1"):
    return {"messageContainer": {"payload": [{"aegiEnergyInfrastructureStatusPublication": {
        "publicationTime": "2026-11-29T12:22:08.315Z",
        "publicationCreator": {"country": "DE", "nationalIdentifier": "BNA000000"},
        "energyInfrastructureSiteStatus": [{
            "reference": {"idG": "site-1"},
            "energyInfrastructureStationStatus": [{
                "reference": {"idG": "station-1"}, "lastUpdated": "2026-11-29T12:22:00Z",
                "refillPointStatus": [
                    {"aegiElectricChargingPointStatus": {
                        "reference": {"idG": "point-1"}, "lastUpdated": lu, "status": {"value": status},
                        "energyRateUpdate": [{"lastUpdated": "2026-11-29T12:00:00Z",
                                              "energyRateReference": {"idG": rate_id},
                                              "energyPrice": [{"priceType": {"value": "pricePerKWh"},
                                                               "value": str(price), "taxIncluded": "True",
                                                               "taxRate": "19"}]}]}},
                    {"aegiElectricChargingPointStatus": {
                        "reference": {"idG": "point-2"}, "status": {"value": "outOfOrder"}}},
                ]}]}]}}]}}


def stat_doc(power="150000", hours_id="oh-1", dup=1):
    point = {"aegiElectricChargingPoint": {
        "idG": "point-1", "currentType": {"value": "dc"},
        "externalIdentifier": [{"identifier": "DE*TST*E1", "typeOfIdentifier": {"value": "extendedG", "extendedValueG": "evseId"}}],
        "connector": [{"connectorType": {"value": "iec62196T2COMBO"}, "maxPowerAtSocket": power},
                      {"connectorType": {"value": "chademo"}, "maxPowerAtSocket": "50000"}],
        "electricEnergy": [{"energyRateByReference": {"idG": "rate-A"}}]}}
    return {"payload": {"aegiEnergyInfrastructureTablePublication": {
        "publicationTime": "2026-11-29T03:00:00Z",
        "publicationCreator": {"nationalIdentifier": "BNA000000"},
        "energyInfrastructureTable": [{
            "energyRate": [{"idG": "rate-A", "lastUpdated": "2026-11-01T00:00:00Z",
                            "energyPrice": [{"priceType": {"value": "pricePerMinute"}, "value": "0.10",
                                             "timeBasedApplicability": {"fromMinute": "240"}}]}],
            "energyInfrastructureSite": [{
                "idG": "site-1", "name": {"values": [{"lang": "de", "value": "Markt Nord"}]},
                "operator": {"afacAnOrganisation": {"legalName": {"values": [{"lang": "de", "value": "Test GmbH"}]},
                             "externalIdentifier": [{"identifier": "DE*TST", "typeOfIdentifier": {"extendedValueG": "operatorId"}}]}},
                "locationReference": {"locPointLocation": {
                    "coordinatesForDisplay": {"latitude": "52.5", "longitude": "13.4"},
                    "locLocationExtensionG": {"FacilityLocation": {"address": {
                        "postcode": "10115", "city": {"values": [{"lang": "de", "value": "Berlin"}]},
                        "addressLine": [{"order": "1", "text": {"values": [{"value": "12"}]}},
                                        {"order": "0", "text": {"values": [{"value": "Hauptstraße"}]}}]}}}}},
                "energyInfrastructureStation": [{
                    "idG": "station-1", "totalMaximumPower": "150000", "numberOfRefillPoints": "1",
                    "operatingHours": {"afacOperatingHoursSpecification": {"idG": hours_id, "overallPeriod": {"x": 1}}},
                    "refillPoint": [copy.deepcopy(point) for _ in range(dup)]}]}]}]}}}


def test_kategorie():
    assert c.kategorie("charging") == "belegt" and c.kategorie("blocked") == "belegt"
    assert c.kategorie("outOfOrder") == "ausser_betrieb" and c.kategorie("removed") == "unbekannt"


def test_dyn_nur_aenderungen():
    st = {"last_file": {}, "status": {}, "price": {}}
    out, prices, stats = defaultdict(list), [], defaultdict(int)
    pd.parse_package(dyn_doc(), "test_dyn", "a", T0, st, out, prices, stats)
    rows = [r for v in out.values() for r in v]
    assert len(rows) == 2 and stats["msgs"] == 2
    r1 = next(r for r in rows if r["point_id"] == "point-1")
    assert (r1["site_id"], r1["station_id"], r1["status_kategorie"]) == ("site-1", "station-1", "belegt")
    r2 = next(r for r in rows if r["point_id"] == "point-2")
    assert r2["last_updated"].isoformat().startswith("2026-11-29T12:22:00")  # fehlt -> Zeit der Säule
    assert len(prices) == 1 and prices[0]["value"] == 0.85 and prices[0]["tax_included"] is True
    # gleiche Meldung erneut -> nichts Neues; neue Tarif-ID bei gleichem Preis -> nichts Neues
    out.clear(); prices.clear()
    pd.parse_package(dyn_doc(rate_id="rate-NEU"), "test_dyn", "b", T0, st, out, prices, stats)
    assert not out and not prices
    # echte Statusänderung -> 1 Zeile
    pd.parse_package(dyn_doc(status="available", lu="2026-11-29T12:30:00Z"), "test_dyn", "c", T0, st, out, prices, stats)
    assert sum(len(v) for v in out.values()) == 1


def snap_doc(punkte, protokoll="snapshotPull", lu="2026-11-29T13:00:00Z", container=True):
    """Paket mit den Ladepunkten {id: status}; protokoll None = ohne exchangeInformation."""
    pub = {"aegiEnergyInfrastructureStatusPublication": {
        "publicationTime": "2026-11-29T13:00:05Z",
        "energyInfrastructureSiteStatus": [{"reference": {"idG": "site-1"}, "energyInfrastructureStationStatus": [{
            "reference": {"idG": "station-1"},
            "refillPointStatus": [{"aegiElectricChargingPointStatus": {
                "reference": {"idG": pid}, "lastUpdated": lu, "status": {"value": stt}}}
                for pid, stt in punkte.items()]}]}]}}
    if not container:
        return {"payload": pub}
    mc = {"payload": [pub]}
    if protokoll:
        mc["exchangeInformation"] = {"exchangeContext": {"codedExchangeProtocol": {"value": protokoll}}}
    return {"messageContainer": mc}


def test_gesamtstand():
    st = {"last_file": {}, "status": {}, "price": {}}
    out, prices, stats, ges = defaultdict(list), [], defaultdict(int), []
    t1, t2, t3 = T0.replace(hour=13, minute=1), T0.replace(hour=14), T0.replace(hour=15)
    alle = {f"p{i}": "available" for i in range(10)}
    pd.parse_package(snap_doc(alle, "deltaPull", lu="2026-11-29T12:00:00Z"), "x_dyn", "a", T0, st, out, prices, stats, ges)
    assert sum(len(v) for v in out.values()) == 10 and not ges  # Delta: keine Gesamtstand-Zeile
    # Teil-Gesamtstand (2 von 10 < 80 %): nichts wird als nicht gemeldet markiert
    out.clear()
    pd.parse_package(snap_doc({"p0": "charging", "p1": "available"}), "x_dyn", "b", t1, st, out, prices, stats, ges)
    rows = [r for v in out.values() for r in v]
    assert [(r["point_id"], r["aus_gesamtstand"]) for r in rows] == [("p0", False)]
    assert (ges[-1]["vollstaendig"], ges[-1]["n_lp"], ges[-1]["n_bekannt"], ges[-1]["n_nicht_gemeldet"]) == (False, 2, 10, 0)
    # vollständiger Gesamtstand (8 von 10): p8, p9 nicht gemeldet; p1 korrigiert
    out.clear()
    voll = {f"p{i}": "available" for i in range(8)} | {"p0": "charging", "p1": "outOfOrder"}
    pd.parse_package(snap_doc(voll, lu="2026-11-29T13:30:00Z"), "x_dyn", "c", t2, st, out, prices, stats, ges)
    rows = {r["point_id"]: r for v in out.values() for r in v}
    assert set(rows) == {"p1", "p8", "p9"}, rows
    assert rows["p1"]["aus_gesamtstand"] and rows["p1"]["status"] == "outOfOrder"
    assert rows["p8"]["status"] == "nicht_gemeldet" and rows["p8"]["status_kategorie"] == "unbekannt"
    assert rows["p8"]["last_updated"] == t2 and rows["p8"]["aus_gesamtstand"]
    g = ges[-1]
    assert (g["vollstaendig"], g["n_korrektur"], g["n_nicht_gemeldet"], g["protokoll"]) == (True, 1, 2, "snapshotPull")
    # nächster Gesamtstand ohne p8/p9: keine erneute Meldung, bekannt sind jetzt 8
    out.clear()
    pd.parse_package(snap_doc(voll, lu="2026-11-29T13:30:00Z"), "x_dyn", "d", t2, st, out, prices, stats, ges)
    assert not out and ges[-1]["n_bekannt"] == 8 and ges[-1]["n_nicht_gemeldet"] == 0
    # p8 taucht wieder auf, mit altem Zeitstempel -> gilt ab Abruf
    pd.parse_package(snap_doc({"p8": "available"}, "deltaPull", lu="2026-11-29T11:00:00Z"), "x_dyn", "e", t3, st, out,
                     prices, stats, ges)
    rows = [r for v in out.values() for r in v]
    assert [(r["point_id"], r["status"], r["last_updated"]) for r in rows] == [("p8", "available", t3)]
    # Paket ohne messageContainer -> Zeile mit container = false
    pd.parse_package(snap_doc({"p0": "charging"}, container=False), "x_dyn", "f", t3, st, out, prices, stats, ges)
    assert (ges[-1]["container"], ges[-1]["protokoll"], ges[-1]["vollstaendig"]) == (False, None, False)


def test_stat_felder_und_preis_referenz():
    sites, stations, points, prices, pub, bna = ps.parse_package(stat_doc())
    s, p = sites[0], points[0]
    assert (s["site_name"], s["operator_id"], s["operator_name"]) == ("Markt Nord", "DE*TST", "Test GmbH")
    assert (s["lat"], s["postcode"], s["city"], s["street"]) == (52.5, "10115", "Berlin", "Hauptstraße 12")
    assert (p["evse_id"], p["max_power_kw"], p["connectors"]) == ("DE*TST*E1", 150.0, "chademo,iec62196T2COMBO")
    assert len(prices) == 1 and prices[0]["price_type"] == "pricePerMinute" and prices[0]["from_minute"] == 240
    assert stations[0]["total_max_kw"] == 150.0 and bna == "BNA000000"


def test_scd_aenderung_und_abbau():
    base = {"sub": "test_stat", "betreiber": "test", "fetched_utc": T0, "source_file": "x"}
    t1, t2, t3 = T0, T0.replace(day=30), T0.replace(day=30, hour=13)
    rows, a, ch, rm = ps.scd_merge([], ps.parse_package(stat_doc())[2], "test_stat", "point_id", DIM_LADEPUNKT, t1, base)
    assert (len(rows), a, ch, rm) == (1, 1, 0, 0)
    # gleiche Daten, Ladepunkt 5x doppelt im Paket -> keine Änderung
    rows, a, ch, rm = ps.scd_merge(rows, ps.parse_package(stat_doc(dup=5))[2], "test_stat", "point_id", DIM_LADEPUNKT, t2, base)
    assert (len(rows), a, ch, rm) == (1, 0, 0, 0)
    # Leistung geändert -> alte Fassung geschlossen, neue offen
    rows, a, ch, rm = ps.scd_merge(rows, ps.parse_package(stat_doc(power="300000"))[2], "test_stat", "point_id", DIM_LADEPUNKT, t2, base)
    assert (len(rows), ch) == (2, 1) and rows[0]["gueltig_bis"] == t2 and rows[1]["gueltig_bis"] is None
    # Ladepunkt verschwindet -> abgebaut
    rows, a, ch, rm = ps.scd_merge(rows, [], "test_stat", "point_id", DIM_LADEPUNKT, t3, base)
    assert rm == 1 and rows[1]["gueltig_bis"] == t3


def test_wechselnde_interne_ids_sind_keine_aenderung():
    base = {"sub": "test_stat", "betreiber": "test", "fetched_utc": T0, "source_file": "x"}
    rows, *_ = ps.scd_merge([], ps.parse_package(stat_doc(hours_id="oh-1"))[1], "test_stat", "station_id", DIM_STATION, T0, base)
    rows, a, ch, rm = ps.scd_merge(rows, ps.parse_package(stat_doc(hours_id="oh-2"))[1], "test_stat", "station_id",
                                   DIM_STATION, T0.replace(day=30), base)
    assert (a, ch, rm) == (0, 0, 0)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok  ", name)
