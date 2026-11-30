"""Referenzdaten Kreise / Bundesländer (NUTS 3, Stand 2024) für 3_gold aufbereiten. Nur bei neuer NUTS-Fassung nötig.

    python etl/ref/make_nuts_ref.py <NUTS_RG_01M_2024_4326_LEVL_3.geojson>

Quelle: Eurostat GISCO, https://gisco-services.ec.europa.eu/distribution/v2/nuts/geojson/
        © EuroGeographics für die Verwaltungsgrenzen.
Ergebnis (nur Deutschland):
    etl/ref/nuts3_de.csv            nuts_id, kreis, bundesland_id, bundesland
    etl/ref/nuts3_de_kanten.parquet  nuts_id, x1, y1, x2, y2  (Polygonkanten, Längen-/Breitengrad)
"""
import csv
import json
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

REF = Path(__file__).resolve().parent

BUNDESLAND = {
    "DE1": "Baden-Württemberg", "DE2": "Bayern", "DE3": "Berlin", "DE4": "Brandenburg", "DE5": "Bremen",
    "DE6": "Hamburg", "DE7": "Hessen", "DE8": "Mecklenburg-Vorpommern", "DE9": "Niedersachsen",
    "DEA": "Nordrhein-Westfalen", "DEB": "Rheinland-Pfalz", "DEC": "Saarland", "DED": "Sachsen",
    "DEE": "Sachsen-Anhalt", "DEF": "Schleswig-Holstein", "DEG": "Thüringen",
}


def rings(geom):
    polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    for poly in polys:
        yield from poly  # Außen- und Innenringe: für die Paritätsregel gleich behandelt


def main(src: str) -> None:
    doc = json.loads(Path(src).read_text(encoding="utf-8"))
    names, edges = [], {"nuts_id": [], "x1": [], "y1": [], "x2": [], "y2": []}
    for f in doc["features"]:
        p = f["properties"]
        if p.get("CNTR_CODE") != "DE":
            continue
        nid = p["NUTS_ID"]
        names.append((nid, p.get("NAME_LATN") or p.get("NUTS_NAME"), nid[:3], BUNDESLAND[nid[:3]]))
        for ring in rings(f["geometry"]):
            for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
                if (x1, y1) != (x2, y2):
                    for k, v in zip(("nuts_id", "x1", "y1", "x2", "y2"), (nid, x1, y1, x2, y2)):
                        edges[k].append(v)
    with open(REF / "nuts3_de.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["nuts_id", "kreis", "bundesland_id", "bundesland"])
        w.writerows(sorted(names))
    pq.write_table(pa.table(edges), REF / "nuts3_de_kanten.parquet", compression="zstd")
    print(f"{len(names)} Kreise, {len(edges['x1'])} Kanten")


if __name__ == "__main__":
    main(sys.argv[1])
