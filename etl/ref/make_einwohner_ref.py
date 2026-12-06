"""Referenzdaten Einwohner je Kreis (NUTS 3) für 3_gold aus Eurostat laden. Einmal im Jahr nach neuer Fortschreibung.

    python etl/ref/make_einwohner_ref.py [JAHR]

Quelle: Eurostat, Datensatz demo_r_pjanaggr3 (Bevölkerung am 1. Januar nach NUTS-3-Regionen, Fortschreibung der
        statistischen Ämter des Bundes und der Länder), https://ec.europa.eu/eurostat/databrowser/view/demo_r_pjanaggr3
        Lizenz: Wiederverwendung erlaubt mit Quellenangabe (© Europäische Union, Eurostat).
Ohne JAHR das jüngste Jahr, für das alle Kreise aus etl/ref/nuts3_de.csv einen Wert haben.
Ergebnis: etl/ref/einwohner_nuts3_de.csv   nuts_id, einwohner, stichtag
"""
import csv
import io
import sys
import urllib.request
from pathlib import Path

REF = Path(__file__).resolve().parent
URL = ("https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/data/demo_r_pjanaggr3/A.NR.T.TOTAL."
       "?format=SDMX-CSV&compressed=false&startPeriod=2020")


def main(jahr: str | None) -> None:
    with open(REF / "nuts3_de.csv", encoding="utf-8") as fh:
        kreise = {r["nuts_id"] for r in csv.DictReader(fh)}
    with urllib.request.urlopen(URL, timeout=120) as resp:
        text = resp.read().decode("utf-8")
    werte: dict[str, dict[str, int]] = {}
    for r in csv.DictReader(io.StringIO(text)):
        if r["geo"] in kreise and r["OBS_VALUE"]:
            werte.setdefault(r["TIME_PERIOD"], {})[r["geo"]] = int(float(r["OBS_VALUE"]))
    vollstaendig = sorted(j for j, w in werte.items() if set(w) == kreise)
    if jahr is None:
        if not vollstaendig:
            sys.exit("kein Jahr mit Werten für alle Kreise")
        jahr = vollstaendig[-1]
    elif jahr not in vollstaendig:
        sys.exit(f"{jahr}: nicht für alle Kreise Werte (vollständig: {', '.join(vollstaendig) or '-'})")
    with open(REF / "einwohner_nuts3_de.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["nuts_id", "einwohner", "stichtag"])
        w.writerows((k, werte[jahr][k], f"{jahr}-01-01") for k in sorted(kreise))
    print(f"{len(kreise)} Kreise, Stichtag 1.1.{jahr}, zusammen {sum(werte[jahr].values()):,} Einwohner")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
