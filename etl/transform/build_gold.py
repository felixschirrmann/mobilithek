"""Gold: 2_silver -> 3_gold (db/SCHEMA.md, Abschnitte 4 und 6). DuckDB-SQL auf Parquet.

    python etl/transform/build_gold.py              # letzte 3 Tage neu; Stamm-, Bestands- und Preistabellen komplett
    python etl/transform/build_gold.py --rebuild    # alles neu
    python etl/transform/build_gold.py --silver DIR --abrufe DIR --gold DIR   # Versuche (z. B. im Scratchpad)

Tage sind Kalendertage in Europe/Berlin. "Stand" = letzte Abrufzeit in den Silver-Daten; der laufende Tag
reicht bis dahin, Zeiträume danach sind offen.

Spalten: `quelle` = Mobilithek-Angebot (in Silver `betreiber`), `betreiber_id` / `betreiber_name` = tatsächlicher
Betreiber (db/SCHEMA.md 4.9). Intern heißt das Angebot weiter `betreiber`; umbenannt wird beim Schreiben.

Tabellennamen: dim_ = Stammdaten, fct_ = Ereignisse, agg_ = Verdichtungen, map_ = Verknüpfungen.

Ablauf
  1. dim_abo, fct_abruf_luecke    erster Abruf je dyn-Abo (Abostart), Abruflücken > 60 min (polls*.csv)
  2. dim_ladepunkt                ein Eintrag je realem Ladepunkt (EVSE-ID), Kreis/Bundesland aus Koordinaten, Betreiber
     map_ladepunkt_zuordnung      jede (quelle, point_id) -> master_id, Stamm- und Statusquelle
     dim_betreiber                ein Eintrag je Betreibername (IDs, Ladepunkte, Namensvarianten)
  3. fct_status_intervall         Status je Ladepunkt von-bis, an Mitternacht geteilt; Partition = Tag
  4. fct_ladevorgang              zusammenhängende Folge charging/occupied (Unterbrechungen < 2 min überbrückt)
  5. agg_tag_ladepunkt, agg_monat_ladepunkt
  6. agg_bestand_monat, agg_preis_monat

Neu gerechnet werden die letzten 3 Tage (Betreiber melden teils Stunden zu spät); ältere Tage bleiben stehen.
Fehlt ein Tag (z. B. VM aus), wird ab dem ersten fehlenden Tag gerechnet.
"""
from __future__ import annotations

import argparse
import os
import pickle
import shutil
import sys
import time
import tomllib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb
import pyarrow.parquet as pq

BASE = Path(__file__).resolve().parents[2]
REF = BASE / "etl" / "ref"
CONFIG = BASE / "config" / "config.toml"
KORREKTUR = REF / "betreiber_korrektur.csv"
# Tabellennamen bis 30.11.2026; werden nach einem erfolgreichen Lauf gelöscht
ALTE_NAMEN = ("abos.parquet", "abruf_luecken.parquet", "ladepunkt_master.parquet", "ladepunkt_zuordnung.parquet",
              "betreiber.parquet", "bestand_monat.parquet", "preis_monat.parquet", "status_intervalle",
              "ladevorgaenge", "tag_ladepunkt", "monat_ladepunkt")

TZ = "Europe/Berlin"
TAGE = 3                  # so viele Tage werden je Lauf neu gerechnet
BRUECKE_S = 120           # kürzere Unterbrechungen eines Ladevorgangs werden überbrückt
MIN_S, MAX_S = 120, 24 * 3600  # plausible Dauer eines Ladevorgangs
LUECKE_S = 3600           # Abruflücke ab dieser Länge -> Ladevorgang unplausibel
LADEND = "('charging', 'occupied')"
OK_HTTP = "(200, 204, 304)"

# Ladepunkt-Kategorie nach Höchstleistung (Vorgabe Nutzer, 30.11.2026)
KATEGORIE_MACRO = """
CREATE OR REPLACE MACRO ladepunkt_kategorie(kw) AS CASE
    WHEN kw IS NULL OR kw <= 0 THEN 'unbekannt'
    WHEN kw <= 22 THEN 'Normalladepunkt (bis 22 kW)'
    WHEN kw < 150 THEN 'Schnellladepunkt (über 22 bis 149 kW)'
    WHEN kw < 300 THEN 'HPC 150-299 kW'
    WHEN kw < 350 THEN 'HPC 300-349 kW'
    ELSE 'HPC ab 350 kW' END
"""


def lst(paths) -> str:
    return "[" + ", ".join(f"'{Path(p).as_posix()}'" for p in paths) + "]"


def ts_sql(d: datetime) -> str:
    return f"TIMESTAMPTZ '{d.astimezone(timezone.utc).isoformat()}'"


class Gold:
    def __init__(self, silver: Path, abrufe: Path, gold: Path, config: Path = CONFIG, log=print,
                 korrektur: Path = KORREKTUR):
        self.silver, self.abrufe, self.gold, self.config, self.log = silver, abrufe, gold, config, log
        self.korrektur = korrektur
        self.c = duckdb.connect()
        self.c.execute("SET TimeZone = 'UTC'")
        self.c.execute(KATEGORIE_MACRO)
        self.gold.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------ Hilfen
    def q(self, sql: str, params=None):
        return self.c.execute(sql, params or [])

    def write(self, query: str, path: Path) -> int:
        """Ergebnis atomar als Parquet schreiben (Zwischendatei *.tmp, die der Abgleich überspringt)."""
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        self.q(f"COPY ({query}) TO '{tmp.as_posix()}' (FORMAT parquet, COMPRESSION zstd)")
        os.replace(tmp, path)
        return pq.ParquetFile(path).metadata.num_rows

    def day_bounds(self, d: date) -> tuple[datetime, datetime]:
        a, b = self.q(f"SELECT epoch(timezone('{TZ}', ?::TIMESTAMP)), epoch(timezone('{TZ}', ?::TIMESTAMP))",
                      [d.isoformat(), (d + timedelta(days=1)).isoformat()]).fetchone()
        return datetime.fromtimestamp(a, timezone.utc), datetime.fromtimestamp(b, timezone.utc)

    def local_date(self, t: datetime) -> date:
        return self.q(f"SELECT CAST(timezone('{TZ}', {ts_sql(t)}) AS DATE)").fetchone()[0]

    def part(self, table: str, key: str, value) -> Path:
        return self.gold / table / f"{key}={value}" / "data.parquet"

    def parts(self, table: str) -> dict[str, Path]:
        d = self.gold / table
        return {p.parent.name.split("=", 1)[1]: p for p in d.glob("*=*/data.parquet")} if d.exists() else {}

    # ------------------------------------------------------------ Silver-Dateien
    def file_index(self) -> list[tuple[str, str, float, float]]:
        """(pfad, datum, min fetched, max fetched) je status_events-Datei; Fußzeilen nur für neue Dateien lesen."""
        state = self.gold / "_state" / "silver_index.pkl"
        cache = pickle.loads(state.read_bytes()) if state.exists() else {}
        out, new = {}, 0
        for f in (self.silver / "status_events").glob("datum=*/*.parquet"):
            st = f.stat()
            key = f.relative_to(self.silver).as_posix()
            c = cache.get(key)
            if c is None or c[0] != (st.st_size, st.st_mtime_ns):
                md = pq.ParquetFile(f).metadata
                col = md.schema.names.index("fetched_utc")
                mins, maxs = [], []
                for i in range(md.num_row_groups):
                    s = md.row_group(i).column(col).statistics
                    if s is not None and s.has_min_max:
                        mins.append(s.min_raw / 1e6)  # Rohwert = Mikrosekunden UTC (ohne Zeitzonen-Paket)
                        maxs.append(s.max_raw / 1e6)
                c = ((st.st_size, st.st_mtime_ns), f.parent.name[6:], min(mins, default=0), max(maxs, default=0))
                new += 1
            out[key] = c
        if new or len(out) != len(cache):
            state.parent.mkdir(parents=True, exist_ok=True)
            tmp = state.with_suffix(".tmp")
            tmp.write_bytes(pickle.dumps(out))
            tmp.replace(state)
        return [((self.silver / k).as_posix(), v[1], v[2], v[3]) for k, v in out.items()]

    # ------------------------------------------------------------ 1. Abos, Lücken
    def build_abos(self):
        with open(self.config, "rb") as f:
            subs = tomllib.load(f).get("subscription", [])
        betr = {}
        for s in subs:
            b = s["name"].rsplit("_", 1)[0] if s["name"].endswith(("_dyn", "_stat")) else s["name"]
            e = betr.setdefault(b, {"aggregator": False, "dyn_abo": False})
            e["aggregator"] |= bool(s.get("aggregator", False))
            e["dyn_abo"] |= s.get("kind") == "dynamic" and s.get("enabled", True)
        self.q("CREATE OR REPLACE TEMP TABLE cfg (betreiber VARCHAR, aggregator BOOLEAN, dyn_abo BOOLEAN)")
        self.c.executemany("INSERT INTO cfg VALUES (?, ?, ?)", [(b, v["aggregator"], v["dyn_abo"]) for b, v in betr.items()])

        polls = sorted(self.abrufe.glob("polls*.csv"))
        if polls:
            # je Datei einzeln lesen: Laptop-Protokoll endet mit \n, VM-Protokoll mit \r\n
            parts = [f"""SELECT ts_utc, name, http FROM read_csv('{f.as_posix()}', header = true, quote = '"', escape = '"', strict_mode = false,
                    columns = {{'ts_utc': 'TIMESTAMPTZ', 'name': 'VARCHAR', 'http': 'INTEGER', 'bytes': 'BIGINT',
                               'ms': 'BIGINT', 'file': 'VARCHAR', 'error': 'VARCHAR'}})
                WHERE name LIKE '%\\_dyn' ESCAPE '\\'""" for f in polls]
            self.q("CREATE OR REPLACE TEMP TABLE polls AS " + " UNION ALL ".join(parts))
        else:
            self.q("CREATE OR REPLACE TEMP TABLE polls (ts_utc TIMESTAMPTZ, name VARCHAR, http INTEGER)")
        old = self.gold / "dim_abo.parquet"
        alt = old if old.exists() else self.gold / "abos.parquet"  # Name bis 30.11.2026
        if alt.exists():  # Spalte hieß bis 30.11.2026 "betreiber", seitdem "quelle"
            col = "quelle" if "quelle" in pq.ParquetFile(alt).schema_arrow.names else "betreiber"
            prev = f"SELECT {col} betreiber, abostart FROM '{alt.as_posix()}'"
        else:
            prev = "SELECT NULL::VARCHAR betreiber, NULL::TIMESTAMPTZ abostart WHERE false"
        # Abostart = erster Abruf mit Daten; einmal festgestellt, bleibt er (polls.csv wird später rotiert)
        self.q(f"""CREATE OR REPLACE TEMP TABLE abos AS
            WITH neu AS (SELECT regexp_replace(name, '_dyn$', '') betreiber, min(ts_utc) abostart
                         FROM polls WHERE http = 200 GROUP BY 1),
                 alle AS (SELECT betreiber, min(abostart) abostart FROM (SELECT * FROM neu UNION ALL {prev}) GROUP BY 1)
            SELECT c.betreiber, a.abostart, coalesce(c.aggregator, false) aggregator, coalesce(c.dyn_abo, false) dyn_abo
            FROM cfg c FULL JOIN alle a USING (betreiber)""")
        self.write("SELECT * RENAME (betreiber AS quelle) FROM abos ORDER BY quelle", old)
        self.q(f"""CREATE OR REPLACE TEMP TABLE luecken AS
            WITH ok AS (SELECT regexp_replace(name, '_dyn$', '') betreiber, ts_utc FROM polls WHERE http IN {OK_HTTP}),
                 g AS (SELECT betreiber, ts_utc von,
                              coalesce(lead(ts_utc) OVER (PARTITION BY betreiber ORDER BY ts_utc), {ts_sql(self.stand)}) bis
                       FROM ok)
            SELECT betreiber, von, bis, round(epoch(bis - von) / 60, 1) dauer_min FROM g WHERE epoch(bis - von) > {LUECKE_S}""")
        n = self.write("SELECT * RENAME (betreiber AS quelle) FROM luecken ORDER BY quelle, von",
                       self.gold / "fct_abruf_luecke.parquet")
        self.log(f"abos: {self.q('SELECT count(*) FROM abos WHERE abostart IS NOT NULL').fetchone()[0]} mit Abostart, "
                 f"{n} Abruflücken > {LUECKE_S // 60} min")

    # ------------------------------------------------------------ 2. Ladepunkte
    def build_master(self):
        s = self.silver
        self.q(f"""CREATE OR REPLACE TEMP TABLE dim_lp AS SELECT * FROM '{(s / "dim_ladepunkt.parquet").as_posix()}'""")
        self.q(f"""CREATE OR REPLACE TEMP TABLE lp AS
            WITH v AS (SELECT *, min(gueltig_von) OVER (PARTITION BY betreiber, point_id) erstmals FROM dim_lp
                       QUALIFY row_number() OVER (PARTITION BY betreiber, point_id ORDER BY gueltig_von DESC) = 1),
                 st AS (SELECT * FROM '{(s / "dim_station.parquet").as_posix()}'
                        QUALIFY row_number() OVER (PARTITION BY betreiber, station_id ORDER BY gueltig_von DESC) = 1),
                 sd AS (SELECT * FROM '{(s / "dim_standort.parquet").as_posix()}'
                        QUALIFY row_number() OVER (PARTITION BY betreiber, site_id ORDER BY gueltig_von DESC) = 1)
            SELECT v.betreiber, v.point_id, v.station_id, v.site_id, v.evse_id,
                   nullif(upper(regexp_replace(v.evse_id, '[^A-Za-z0-9]', '', 'g')), '') evse_key,
                   v.current_type, v.max_power_kw, ladepunkt_kategorie(v.max_power_kw) ladepunkt_kategorie,
                   v.connectors, v.number_of_connectors, v.usage_type,
                   v.gueltig_bis IS NULL gemeldet, v.erstmals, v.gueltig_bis entfernt,
                   coalesce(st.operator_id, sd.operator_id) operator_id, coalesce(st.operator_name, sd.operator_name) operator_name,
                   sd.site_name, coalesce(st.street, sd.street) street, coalesce(st.postcode, sd.postcode) postcode,
                   coalesce(st.city, sd.city) city, coalesce(st.lat, sd.lat) lat, coalesce(st.lon, sd.lon) lon,
                   coalesce(st.nuts, sd.nuts) nuts_gemeldet, st.bnetza_id,
                   coalesce(a.aggregator, false) aggregator, coalesce(a.dyn_abo AND a.abostart IS NOT NULL, false) hat_dyn
            FROM v LEFT JOIN st USING (betreiber, station_id) LEFT JOIN sd ON sd.betreiber = v.betreiber AND sd.site_id = v.site_id
            LEFT JOIN abos a ON a.betreiber = v.betreiber""")
        self.geo()
        self.betreiber_namen()
        # Stammquelle: gemeldet vor entfernt, Betreiber vor Sammelanbieter, mit dyn-Daten vor ohne
        # Statusquelle: unter denen mit dyn-Daten ebenso
        self.q("""CREATE OR REPLACE TEMP TABLE zuordnung AS
            WITH m AS (SELECT *, coalesce(evse_key, betreiber || ':' || point_id) master_id FROM lp)
            SELECT betreiber, point_id, master_id, evse_id, ladepunkt_kategorie, aggregator, gemeldet, hat_dyn,
                   row_number() OVER (PARTITION BY master_id ORDER BY gemeldet DESC, aggregator, hat_dyn DESC, betreiber, point_id) = 1
                       ist_stammquelle,
                   hat_dyn AND row_number() OVER (PARTITION BY master_id ORDER BY hat_dyn DESC, gemeldet DESC, aggregator,
                                                  betreiber, point_id) = 1 ist_statusquelle
            FROM m""")
        self.q("""CREATE OR REPLACE TEMP TABLE master AS
            WITH q AS (SELECT master_id, count(*) n_quellen, string_agg(betreiber, ',' ORDER BY betreiber) quellen,
                              bool_or(gemeldet) gemeldet, any_value(betreiber) FILTER (WHERE ist_statusquelle) status_betreiber,
                              any_value(point_id) FILTER (WHERE ist_statusquelle) status_point_id
                       FROM zuordnung GROUP BY 1),
                 e AS (SELECT z.master_id, min(lp.erstmals) erstmals FROM zuordnung z JOIN lp USING (betreiber, point_id) GROUP BY 1)
            SELECT z.master_id, lp.evse_id, lp.betreiber, lp.point_id, lp.station_id, lp.site_id, q.gemeldet,
                   e.erstmals, CASE WHEN NOT q.gemeldet THEN lp.entfernt END entfernt,
                   lp.current_type, lp.max_power_kw, lp.ladepunkt_kategorie, lp.connectors, lp.number_of_connectors, lp.usage_type,
                   lp.betreiber_id, lp.betreiber_id_herkunft, lp.betreiber_name, lp.betreiber_name_quelle,
                   lp.operator_id, lp.operator_name, lp.site_name, lp.street, lp.postcode, lp.city, lp.lat, lp.lon,
                   lp.kreis_id, lp.kreis, lp.bundesland_id, lp.bundesland, lp.geo_quelle, lp.bnetza_id,
                   lp.aggregator, q.status_betreiber, q.status_point_id, q.n_quellen, q.quellen
            FROM zuordnung z JOIN lp USING (betreiber, point_id) JOIN q USING (master_id) JOIN e USING (master_id)
            WHERE z.ist_stammquelle""")
        # Betreiber je Angebotszeile = Betreiber des realen Ladepunkts (einheitlich über alle Quellen)
        self.q("""CREATE OR REPLACE TEMP TABLE bz AS
            SELECT z.betreiber, z.point_id, ma.betreiber_id, ma.betreiber_name
            FROM zuordnung z JOIN master ma USING (master_id)""")
        n_z = self.write("""SELECT z.* RENAME (betreiber AS quelle), b.betreiber_id, b.betreiber_name
                            FROM zuordnung z JOIN bz b USING (betreiber, point_id) ORDER BY z.master_id, quelle""",
                         self.gold / "map_ladepunkt_zuordnung.parquet")
        n = self.write("SELECT * RENAME (betreiber AS quelle, status_betreiber AS status_quelle) FROM master ORDER BY master_id",
                       self.gold / "dim_ladepunkt.parquet")
        n_b = self.write("""
            WITH v AS (SELECT lp.betreiber_name, lp.name_roh, count(*) n FROM lp JOIN zuordnung z USING (betreiber, point_id)
                       WHERE z.ist_stammquelle AND lp.gemeldet AND lp.name_roh IS NOT NULL GROUP BY ALL),
                 vv AS (SELECT betreiber_name, count(*) namen_varianten,
                               string_agg(name_roh, ' | ' ORDER BY rn) FILTER (WHERE rn <= 5) namen_beispiele
                        FROM (SELECT *, row_number() OVER (PARTITION BY betreiber_name ORDER BY n DESC, name_roh) rn FROM v)
                        GROUP BY 1),
                 g AS (SELECT betreiber_name, string_agg(DISTINCT betreiber_name_quelle, ',') betreiber_name_quelle,
                              count(*) FILTER (WHERE gemeldet) ladepunkte_gemeldet, count(*) ladepunkte,
                              string_agg(DISTINCT betreiber_id, ',' ORDER BY betreiber_id) betreiber_ids,
                              string_agg(DISTINCT betreiber, ',' ORDER BY betreiber) quellen
                       FROM master GROUP BY 1)
            SELECT g.*, coalesce(vv.namen_varianten, 0) namen_varianten, vv.namen_beispiele
            FROM g LEFT JOIN vv USING (betreiber_name) ORDER BY ladepunkte_gemeldet DESC, betreiber_name""",
                         self.gold / "dim_betreiber.parquet")
        geo = self.q("SELECT count(*) FILTER (WHERE bundesland IS NULL), count(*) FILTER (WHERE status_betreiber IS NULL) "
                     "FROM master WHERE gemeldet").fetchone()
        self.log(f"dim_ladepunkt: {n} Ladepunkte aus {n_z} Angeboten; gemeldet ohne Bundesland: {geo[0]}, "
                 f"gemeldet ohne Statusquelle: {geo[1]}; {n_b} Betreiber")

    def betreiber_namen(self):
        """Betreiber je Angebotszeile (db/SCHEMA.md 4.9).
        betreiber_id: Betreiberkennung der EVSE-ID (CC*XXX), sonst aus point_id, sonst aus operator_id.
                      Oft die Kennung einer Plattform, nicht des Betreibers selbst.
        betreiber_name: Korrekturregel (etl/ref/betreiber_korrektur.csv), sonst gemeldeter Name in der häufigsten
                        Schreibweise (Groß-/Kleinschreibung, Leer- und Satzzeichen zusammengefasst), sonst häufigster
                        Name der ID, sonst die Quelle."""
        if self.korrektur.exists():
            self.q(f"""CREATE OR REPLACE TEMP TABLE regeln AS
                SELECT row_number() OVER () nr, nullif(trim(betreiber_id), '') betreiber_id,
                       nullif(trim(name_muster), '') name_muster, trim(betreiber_name) betreiber_name
                FROM read_csv('{self.korrektur.as_posix()}', header = true, all_varchar = true, comment = '#')
                WHERE nullif(trim(betreiber_name), '') IS NOT NULL""")
        else:
            self.q("CREATE OR REPLACE TEMP TABLE regeln (nr BIGINT, betreiber_id VARCHAR, name_muster VARCHAR, betreiber_name VARCHAR)")
        self.q(r"""CREATE OR REPLACE TEMP TABLE lp AS
            WITH a AS (SELECT lp.*, coalesce(evse_key, '') ek,
                              upper(regexp_replace(coalesce(point_id, ''), '[^A-Za-z0-9]', '', 'g')) pk,
                              upper(regexp_replace(coalesce(operator_id, ''), '[^A-Za-z0-9]', '', 'g')) ok,
                              nullif(trim(regexp_replace(operator_name, '\s+', ' ', 'g')), '') name_roh FROM lp),
                 b AS (SELECT a.*, CASE WHEN regexp_matches(ek, '^[A-Z]{2}[A-Z0-9]{3}E') THEN 'evse'
                                        WHEN regexp_matches(pk, '^[A-Z]{2}[A-Z0-9]{3}E[A-Z0-9]') THEN 'point_id'
                                        WHEN regexp_matches(ok, '^[A-Z]{2}[A-Z0-9]{3}$|^[A-Z0-9]{3}$') THEN 'operator_id'
                                   END betreiber_id_herkunft FROM a),
                 c AS (SELECT b.*, CASE betreiber_id_herkunft WHEN 'evse' THEN left(ek, 5) WHEN 'point_id' THEN left(pk, 5)
                                        WHEN 'operator_id' THEN CASE WHEN length(ok) = 3 THEN 'DE' || ok ELSE ok END END k,
                              nullif(regexp_replace(lower(name_roh), '[^a-z0-9äöüß]', '', 'g'), '') nk FROM b),
                 d AS (SELECT c.* EXCLUDE (k), CASE WHEN k IS NOT NULL THEN left(k, 2) || '*' || substr(k, 3, 3) END betreiber_id
                       FROM c),
                 r AS (SELECT d.betreiber, d.point_id,
                              arg_min(replace(g.betreiber_name, '{id}', coalesce(d.betreiber_id, '?')), g.nr) name_regel
                       FROM d JOIN regeln g ON (g.betreiber_id IS NULL OR g.betreiber_id = d.betreiber_id)
                                           AND (g.name_muster IS NULL OR d.name_roh ILIKE g.name_muster) AND g.betreiber_name NOT LIKE '%{owner}%'
                       GROUP BY ALL),
                 v AS (SELECT nk, arg_max(name_roh, n) name_haeufig
                       FROM (SELECT nk, name_roh, count(*) n FROM d WHERE nk IS NOT NULL GROUP BY ALL) GROUP BY nk),
                 i AS (SELECT betreiber_id, arg_max(name_roh, n) name_id
                       FROM (SELECT betreiber_id, name_roh, count(*) n FROM d
                             WHERE betreiber_id IS NOT NULL AND name_roh IS NOT NULL GROUP BY ALL) GROUP BY betreiber_id)
            SELECT d.* EXCLUDE (ek, pk, ok, nk),
                   coalesce(r.name_regel, v.name_haeufig, i.name_id, d.betreiber) betreiber_name,
                   CASE WHEN r.name_regel IS NOT NULL THEN 'korrektur' WHEN v.name_haeufig IS NOT NULL THEN 'gemeldet'
                        WHEN i.name_id IS NOT NULL THEN 'id' ELSE 'quelle' END betreiber_name_quelle
            FROM d LEFT JOIN r USING (betreiber, point_id) LEFT JOIN v USING (nk)
            LEFT JOIN i ON i.betreiber_id = d.betreiber_id""")

    def geo(self):
        """Kreis / Bundesland aus Koordinaten (Punkt-in-Polygon über NUTS-3-Grenzkanten, Paritätsregel);
        Ergebnisse je Koordinate zwischengespeichert. Ersatz: gemeldeter NUTS-Code."""
        cache = self.gold / "_state" / "geo_cache.parquet"
        kanten, namen = (REF / "nuts3_de_kanten.parquet").as_posix(), (REF / "nuts3_de.csv").as_posix()
        self.q(f"CREATE OR REPLACE TEMP TABLE nuts AS SELECT * FROM read_csv('{namen}', header = true, all_varchar = true)")
        self.q("CREATE OR REPLACE TEMP TABLE geo_cache (lat DOUBLE, lon DOUBLE, kreis_id VARCHAR, methode VARCHAR)")
        if cache.exists():
            self.q(f"INSERT INTO geo_cache SELECT * FROM '{cache.as_posix()}'")
        self.q("""CREATE OR REPLACE TEMP TABLE pts AS SELECT DISTINCT lat, lon FROM lp
                  WHERE lat IS NOT NULL AND lon IS NOT NULL AND NOT EXISTS
                  (SELECT 1 FROM geo_cache g WHERE g.lat = lp.lat AND g.lon = lp.lon)""")
        neu = self.q("SELECT count(*) FROM pts").fetchone()[0]
        if neu:
            self.q(f"""INSERT INTO geo_cache
                WITH k AS (SELECT * FROM '{kanten}'),
                     b AS (SELECT nuts_id, min(least(x1, x2)) x0, max(greatest(x1, x2)) x9,
                                  min(least(y1, y2)) y0, max(greatest(y1, y2)) y9 FROM k GROUP BY 1),
                     c AS (SELECT p.lat, p.lon, b.nuts_id FROM pts p JOIN b
                           ON p.lon BETWEEN b.x0 AND b.x9 AND p.lat BETWEEN b.y0 AND b.y9),
                     h AS (SELECT c.lat, c.lon, c.nuts_id, count(*) n FROM c JOIN k
                           ON k.nuts_id = c.nuts_id AND c.lat >= least(k.y1, k.y2) AND c.lat < greatest(k.y1, k.y2)
                              AND c.lon < k.x1 + (c.lat - k.y1) * (k.x2 - k.x1) / (k.y2 - k.y1)
                           GROUP BY ALL HAVING n % 2 = 1)
                SELECT p.lat, p.lon, min(h.nuts_id), CASE WHEN min(h.nuts_id) IS NOT NULL THEN 'koordinaten' END
                FROM pts p LEFT JOIN h USING (lat, lon) GROUP BY ALL""")
            # knapp außerhalb der Grenzlinie (Küste, Landesgrenze): Kreis des nächsten zugeordneten Punkts bis ca. 5 km
            self.q("""UPDATE geo_cache g SET kreis_id = n.kreis_id, methode = 'naechster_punkt' FROM (
                    SELECT u.lat, u.lon,
                           arg_min(r.kreis_id, (r.lat - u.lat) ^ 2 + ((r.lon - u.lon) * cos(radians(u.lat))) ^ 2) kreis_id
                    FROM geo_cache u JOIN geo_cache r ON r.methode = 'koordinaten'
                         AND r.lat BETWEEN u.lat - 0.045 AND u.lat + 0.045 AND r.lon BETWEEN u.lon - 0.075 AND u.lon + 0.075
                    WHERE u.kreis_id IS NULL GROUP BY ALL) n
                WHERE g.lat = n.lat AND g.lon = n.lon""")
            self.write("SELECT * FROM geo_cache", cache)
        self.q("""CREATE OR REPLACE TEMP TABLE lp AS
            WITH x AS (SELECT lp.*, g.kreis_id kreis_geo, g.methode,
                              CASE WHEN lp.nuts_gemeldet LIKE 'DE%' THEN lp.nuts_gemeldet END nuts_de FROM lp
                       LEFT JOIN geo_cache g USING (lat, lon))
            SELECT x.* EXCLUDE (kreis_geo, nuts_de, methode),
                   coalesce(x.kreis_geo, n2.nuts_id) kreis_id, coalesce(n1.kreis, n2.kreis) kreis,
                   coalesce(n1.bundesland_id, n2.bundesland_id, n3.bundesland_id) bundesland_id,
                   coalesce(n1.bundesland, n2.bundesland, n3.bundesland) bundesland,
                   CASE WHEN x.kreis_geo IS NOT NULL THEN x.methode WHEN n3.bundesland IS NOT NULL THEN 'nuts_gemeldet'
                   END geo_quelle
            FROM x LEFT JOIN nuts n1 ON n1.nuts_id = x.kreis_geo
            LEFT JOIN nuts n2 ON n2.nuts_id = x.nuts_de AND x.kreis_geo IS NULL
            LEFT JOIN (SELECT DISTINCT bundesland_id, bundesland FROM nuts) n3
                   ON n3.bundesland_id = left(x.nuts_de, 3) AND x.kreis_geo IS NULL""")
        if neu:
            self.log(f"geo: {neu} neue Koordinaten zugeordnet")

    # ------------------------------------------------------------ 3. Statusintervalle (je Tag)
    def build_intervalle(self, d: date, files) -> int:
        d0, d1 = self.day_bounds(d)
        utc_days = {(d0).date().isoformat(), (d1 - timedelta(microseconds=1)).date().isoformat()}
        lo, hi = (d0 - timedelta(days=1)).timestamp(), d1.timestamp()
        sel = [p for p, datum, fmin, fmax in files if datum in utc_days or (fmax >= lo and fmin < hi)]
        prev = self.part("fct_status_intervall", "datum", d - timedelta(days=1))
        carry = (f"SELECT quelle betreiber, point_id, status, kategorie, operation_status, seit FROM '{prev.as_posix()}' WHERE letztes"
                 if prev.exists() else
                 "SELECT NULL::VARCHAR betreiber, NULL::VARCHAR point_id, NULL::VARCHAR status, NULL::VARCHAR kategorie, "
                 "NULL::VARCHAR operation_status, NULL::TIMESTAMPTZ seit WHERE false")
        ev = (f"SELECT betreiber, point_id, status, status_kategorie kategorie, operation_status, last_updated lu, fetched_utc "
              f"FROM read_parquet({lst(sel)}, union_by_name = true)" if sel else
              "SELECT NULL::VARCHAR betreiber, NULL::VARCHAR point_id, NULL::VARCHAR status, NULL::VARCHAR kategorie, "
              "NULL::VARCHAR operation_status, NULL::TIMESTAMPTZ lu, NULL::TIMESTAMPTZ fetched_utc WHERE false")
        D0, D1, ST = ts_sql(d0), ts_sql(d1), ts_sql(self.stand)
        ende = f"least({D1}, {ST})"
        query = f"""
            WITH e AS ({ev}),
                 carry AS ({carry}),
                 neu AS (   -- erster bekannter Zustand von Ladepunkten, die bisher fehlten (Meldung mit älterem Zeitstempel)
                    SELECT e.* FROM e ANTI JOIN carry USING (betreiber, point_id)
                    WHERE e.lu < {D0} AND e.fetched_utc >= {D0} - INTERVAL 1 DAY AND e.fetched_utc < {D1}
                    QUALIFY row_number() OVER (PARTITION BY betreiber, point_id ORDER BY lu DESC, fetched_utc DESC) = 1),
                 alle AS (
                    SELECT betreiber, point_id, status, kategorie, operation_status, seit, {D0} t FROM carry
                    UNION ALL SELECT betreiber, point_id, status, kategorie, operation_status, lu, {D0} FROM neu
                    UNION ALL SELECT DISTINCT betreiber, point_id, status, kategorie, operation_status, lu, lu FROM e
                              WHERE lu >= {D0} AND lu < {D1} AND lu <= {ST}),  -- Uhr des Betreibers vor: nächster Lauf
                 j AS (SELECT a.*, greatest(a.t, ab.abostart) von FROM alle a JOIN abos ab USING (betreiber)
                       WHERE ab.abostart IS NOT NULL
                       QUALIFY row_number() OVER (PARTITION BY a.betreiber, a.point_id, von ORDER BY a.seit DESC) = 1),
                 p AS (SELECT *, coalesce(lead(von) OVER (PARTITION BY betreiber, point_id ORDER BY von), {ende}) bis,
                              lead(von) OVER (PARTITION BY betreiber, point_id ORDER BY von) IS NULL letztes FROM j),
                 l AS (SELECT p.betreiber, p.point_id, p.von,
                              sum(epoch(least(p.bis, g.bis) - greatest(p.von, g.von))) luecke_s
                       FROM p JOIN luecken g ON g.betreiber = p.betreiber AND g.von < p.bis AND g.bis > p.von GROUP BY ALL)
            SELECT DATE '{d.isoformat()}' datum, p.betreiber quelle, p.point_id, b.betreiber_id, b.betreiber_name,
                   coalesce(k.ladepunkt_kategorie, 'unbekannt') ladepunkt_kategorie,
                   p.status, p.kategorie, p.operation_status,
                   p.seit, p.von, p.bis, epoch(p.bis - p.von) dauer_s, coalesce(l.luecke_s, 0) luecke_s,
                   p.letztes AND {D1} > {ST} offen, p.letztes
            FROM p LEFT JOIN l USING (betreiber, point_id, von)
            LEFT JOIN lp k ON k.betreiber = p.betreiber AND k.point_id = p.point_id
            LEFT JOIN bz b ON b.betreiber = p.betreiber AND b.point_id = p.point_id
            WHERE p.von < p.bis OR (p.letztes AND p.von <= p.bis)
            ORDER BY p.betreiber, p.point_id, p.von"""
        return self.write(query, self.part("fct_status_intervall", "datum", d))

    # ------------------------------------------------------------ 4. Ladevorgänge
    def build_ladevorgaenge(self, days: list[date]) -> int:
        """Ladevorgänge mit Beginn an den Tagen `days`; gelesen werden die Intervalle ab dem Vortag bis 2 Tage danach."""
        have = self.parts("fct_status_intervall")
        want = [(days[0] + timedelta(days=i)).isoformat() for i in range(-1, (days[-1] - days[0]).days + 3)]
        files = [have[k] for k in want if k in have]
        if not files:
            return 0
        ST = ts_sql(self.stand)
        self.q(f"""CREATE OR REPLACE TEMP TABLE lv AS
            WITH pc AS (SELECT * RENAME (quelle AS betreiber) FROM read_parquet({lst(files)})),
                 iv AS (SELECT betreiber, point_id, seit, status, operation_status, min(von) von, max(bis) bis,
                               bool_or(offen) offen, sum(luecke_s) luecke_s, sum(dauer_s) dauer_s
                        FROM pc GROUP BY ALL),
                 a AS (SELECT *, status IN {LADEND} ladend,
                              lag(status IN {LADEND}) OVER w pl, lead(status IN {LADEND}) OVER w nl FROM iv
                       WINDOW w AS (PARTITION BY betreiber, point_id ORDER BY von)),
                 b AS (SELECT *, ladend OR (NOT offen AND dauer_s < {BRUECKE_S} AND coalesce(pl, false) AND coalesce(nl, false)) l
                       FROM a),
                 c AS (SELECT *, l AND NOT coalesce(lag(l) OVER w, false) start FROM b
                       WINDOW w AS (PARTITION BY betreiber, point_id ORDER BY von)),
                 d AS (SELECT *, sum(start::INT) OVER (PARTITION BY betreiber, point_id ORDER BY von) grp FROM c),
                 s AS (SELECT betreiber, point_id, grp, arg_min(seit, von) beginn, max(bis) bis_max, bool_or(offen) offen,
                              sum(luecke_s) luecke_s, count(*) FILTER (WHERE NOT ladend) n_ueberbrueckt,
                              sum(dauer_s) FILTER (WHERE status = 'charging') charging_s,
                              sum(dauer_s) FILTER (WHERE status = 'occupied') occupied_s,
                              string_agg(DISTINCT status, ',' ORDER BY status) status_werte
                       FROM d WHERE l GROUP BY ALL)
            SELECT CAST(timezone('{TZ}', greatest(s.beginn, ab.abostart)) AS DATE) datum,
                   s.betreiber, s.point_id, s.beginn, CASE WHEN NOT s.offen THEN s.bis_max END ende,
                   CASE WHEN NOT s.offen THEN round(epoch(s.bis_max - s.beginn) / 60, 2) END dauer_min,
                   s.offen laeuft, s.beginn < ab.abostart beginn_vor_abostart,
                   coalesce(s.charging_s, 0) charging_s, coalesce(s.occupied_s, 0) occupied_s, s.n_ueberbrueckt,
                   s.status_werte, s.luecke_s,
                   CASE WHEN s.offen AND epoch({ST} - s.beginn) > {MAX_S} THEN 'zu_lang'
                        WHEN s.offen THEN 'laeuft'
                        WHEN epoch(s.bis_max - s.beginn) < {MIN_S} THEN 'zu_kurz'
                        WHEN epoch(s.bis_max - s.beginn) > {MAX_S} THEN 'zu_lang'
                        WHEN s.luecke_s > 0 THEN 'luecke' END grund
            FROM s JOIN abos ab USING (betreiber)""")
        self.q(f"""DELETE FROM lv WHERE datum < DATE '{days[0].isoformat()}' OR datum > DATE '{days[-1].isoformat()}'""")
        # Preise zum Beginn
        self.q(f"""CREATE OR REPLACE TEMP TABLE pz_in AS SELECT row_number() OVER () id, betreiber, point_id, beginn t,
                   CAST(timezone('{TZ}', beginn) AS TIME) t_tag FROM lv""")
        self.preise_zu("pz_in", "pz_out")
        n = 0
        for d in days:
            n += self.write(f"""
                SELECT lv.datum, z.master_id, coalesce(z.ist_statusquelle, false) ist_statusquelle,
                       coalesce(k.ladepunkt_kategorie, 'unbekannt') ladepunkt_kategorie, k.current_type,
                       lv.betreiber quelle, lv.point_id, k.betreiber_id, k.betreiber_name,
                       lv.* EXCLUDE (datum, betreiber, point_id), lv.grund IS NULL plausibel,
                       p.preis_quelle, p.kwh_preis, p.minuten_preis, p.blockier_preis, p.blockier_ab_min, p.grundpreis,
                       p.tageszeitabhaengig
                FROM lv JOIN pz_in i ON i.betreiber = lv.betreiber AND i.point_id = lv.point_id AND i.t = lv.beginn
                LEFT JOIN pz_out p USING (id)
                LEFT JOIN zuordnung z ON z.betreiber = lv.betreiber AND z.point_id = lv.point_id
                LEFT JOIN (SELECT l.betreiber, l.point_id, l.ladepunkt_kategorie, l.current_type, b.betreiber_id, b.betreiber_name
                           FROM lp l LEFT JOIN bz b USING (betreiber, point_id)) k
                       ON k.betreiber = lv.betreiber AND k.point_id = lv.point_id
                WHERE lv.datum = DATE '{d.isoformat()}' ORDER BY lv.betreiber, lv.point_id, lv.beginn""",
                            self.part("fct_ladevorgang", "datum", d))
        return n

    # ------------------------------------------------------------ Preise
    def load_preise(self):
        f = (self.silver / "preise").as_posix()
        self.q(f"""CREATE OR REPLACE TEMP TABLE pz_rows AS
            SELECT quelle, betreiber, point_id, gueltig_ab, price_type, value, from_minute, valid_from, valid_to,
                   time_from IS NOT NULL tageszeit,
                   try_cast(left(time_from, 8) AS TIME) tf, try_cast(left(time_to, 8) AS TIME) tt
            FROM read_parquet('{f}/*.parquet', union_by_name = true)""")
        for qu in ("dyn", "stat"):
            self.q(f"""CREATE OR REPLACE TEMP TABLE pz_{qu} AS
                SELECT DISTINCT betreiber, point_id, gueltig_ab FROM pz_rows WHERE quelle = '{qu}'""")
            self.q(f"""CREATE OR REPLACE TEMP TABLE pz_{qu}_first AS
                SELECT betreiber, point_id, min(gueltig_ab) g FROM pz_{qu} GROUP BY ALL""")
        # Inhalt eines Preisstands ohne valid_from/valid_to (chargecloud verschiebt sie täglich ohne Preisänderung)
        self.q("""CREATE OR REPLACE TEMP TABLE pz_sig AS
            SELECT quelle, betreiber, point_id, gueltig_ab,
                   md5(string_agg(concat_ws('/', price_type, value, from_minute, tf, tt), '|'
                                  ORDER BY price_type, value, from_minute, tf, tt)) sig
            FROM pz_rows GROUP BY ALL""")

    def preise_zu(self, src: str, out: str):
        """src (id, betreiber, point_id, t, t_tag) -> out: Preise, die zum Zeitpunkt t galten (Tageszeit t_tag).
        Vorrang: dyn-Preis vor stat-Preis; gibt es zu t noch keinen, gilt der erste bekannte.
        Mehrere passende Zeilen (z. B. je Zahlungsmittel) -> günstigste."""
        self.q(f"""CREATE OR REPLACE TEMP TABLE {out} AS
            WITH a AS (SELECT s.*, d.gueltig_ab gd, st.gueltig_ab gs FROM {src} s
                       ASOF LEFT JOIN pz_dyn d ON d.betreiber = s.betreiber AND d.point_id = s.point_id AND s.t >= d.gueltig_ab
                       ASOF LEFT JOIN pz_stat st ON st.betreiber = s.betreiber AND st.point_id = s.point_id AND s.t >= st.gueltig_ab),
                 b AS (SELECT a.id, a.betreiber, a.point_id, a.t, a.t_tag,
                              CASE WHEN gd IS NOT NULL THEN 'dyn' WHEN gs IS NOT NULL THEN 'stat'
                                   WHEN fd.g IS NOT NULL THEN 'dyn' WHEN fs.g IS NOT NULL THEN 'stat' END quelle,
                              coalesce(gd, gs, fd.g, fs.g) g
                       FROM a LEFT JOIN pz_dyn_first fd USING (betreiber, point_id)
                       LEFT JOIN pz_stat_first fs USING (betreiber, point_id)),
                 r AS (SELECT b.id, b.quelle, p.price_type, p.value, coalesce(p.from_minute, 0) ab, p.tageszeit,
                              (p.tf IS NULL OR p.tt IS NULL OR CASE WHEN p.tf <= p.tt THEN b.t_tag BETWEEN p.tf AND p.tt
                                                                    ELSE b.t_tag >= p.tf OR b.t_tag <= p.tt END)
                              AND (p.valid_from IS NULL OR p.valid_from <= b.t) AND (p.valid_to IS NULL OR p.valid_to > b.t) ok
                       FROM b LEFT JOIN pz_rows p ON p.quelle = b.quelle AND p.betreiber = b.betreiber
                            AND p.point_id = b.point_id AND p.gueltig_ab = b.g)
            SELECT id, any_value(quelle) preis_quelle,
                   coalesce(min(value) FILTER (ok AND price_type = 'pricePerKWh' AND ab = 0),
                            min(value) FILTER (price_type = 'pricePerKWh' AND ab = 0)) kwh_preis,
                   coalesce(min(value) FILTER (ok AND price_type = 'pricePerMinute' AND ab = 0),
                            min(value) FILTER (price_type = 'pricePerMinute' AND ab = 0)) minuten_preis,
                   coalesce(min(value) FILTER (ok AND price_type = 'pricePerMinute' AND ab > 0 AND value > 0),
                            min(value) FILTER (price_type = 'pricePerMinute' AND ab > 0 AND value > 0)) blockier_preis,
                   coalesce(min(ab) FILTER (ok AND price_type = 'pricePerMinute' AND ab > 0 AND value > 0),
                            min(ab) FILTER (price_type = 'pricePerMinute' AND ab > 0 AND value > 0)) blockier_ab_min,
                   coalesce(min(value) FILTER (ok AND price_type IN ('basePrice', 'flatRate')),
                            min(value) FILTER (price_type IN ('basePrice', 'flatRate'))) grundpreis,
                   coalesce(bool_or(tageszeit), false) tageszeitabhaengig
            FROM r GROUP BY id""")

    # ------------------------------------------------------------ 5. Tage, Monate
    def build_tag(self, d: date) -> int:
        d0, d1 = self.day_bounds(d)
        iv, lv = self.part("fct_status_intervall", "datum", d), self.part("fct_ladevorgang", "datum", d)
        if not iv.exists():
            return 0
        lv_sql = (f"SELECT * RENAME (quelle AS betreiber) FROM '{lv.as_posix()}'" if lv.exists() else
                  "SELECT NULL::VARCHAR betreiber, NULL::VARCHAR point_id, NULL::BOOLEAN plausibel, NULL::DOUBLE dauer_min WHERE false")
        tag_s = (min(d1, self.stand) - d0).total_seconds()
        return self.write(f"""
            WITH i AS (SELECT betreiber, point_id,
                              sum(dauer_s) FILTER (WHERE kategorie = 'frei') frei_s,
                              sum(dauer_s) FILTER (WHERE kategorie = 'belegt') belegt_s,
                              sum(dauer_s) FILTER (WHERE kategorie = 'ausser_betrieb') ausser_betrieb_s,
                              sum(dauer_s) FILTER (WHERE kategorie = 'unbekannt') unbekannt_s,
                              sum(dauer_s) FILTER (WHERE status IN {LADEND}) ladend_s,
                              sum(dauer_s) erfasst_s, sum(luecke_s) luecke_s,
                              count(*) FILTER (WHERE von = seit) n_statuswechsel
                       FROM (SELECT * RENAME (quelle AS betreiber) FROM '{iv.as_posix()}') GROUP BY ALL),
                 l AS (SELECT betreiber, point_id, count(*) FILTER (WHERE plausibel) n_ladevorgaenge,
                              count(*) FILTER (WHERE NOT plausibel) n_unplausibel,
                              avg(dauer_min) FILTER (WHERE plausibel) dauer_mittel_min,
                              median(dauer_min) FILTER (WHERE plausibel) dauer_median_min,
                              sum(dauer_min) FILTER (WHERE plausibel) / 60 ladezeit_h
                       FROM ({lv_sql}) GROUP BY ALL)
            SELECT DATE '{d.isoformat()}' datum, z.master_id, coalesce(z.ist_statusquelle, false) ist_statusquelle,
                   i.betreiber quelle, i.point_id, b.betreiber_id, b.betreiber_name,
                   coalesce(k.ladepunkt_kategorie, 'unbekannt') ladepunkt_kategorie, k.current_type,
                   coalesce(l.n_ladevorgaenge, 0) n_ladevorgaenge, coalesce(l.n_unplausibel, 0) n_unplausibel,
                   l.dauer_mittel_min, l.dauer_median_min, coalesce(l.ladezeit_h, 0) ladezeit_h,
                   round(100 * coalesce(i.belegt_s, 0) / nullif(coalesce(i.frei_s, 0) + coalesce(i.belegt_s, 0), 0), 2) auslastung_pct,
                   round(100 * coalesce(i.ladend_s, 0) / nullif(coalesce(i.frei_s, 0) + coalesce(i.belegt_s, 0), 0), 2) ladend_pct,
                   round(coalesce(i.ausser_betrieb_s, 0) / 3600, 3) ausfall_h, round(coalesce(i.unbekannt_s, 0) / 3600, 3) unbekannt_h,
                   round(100 * (i.erfasst_s - i.luecke_s) / {tag_s}, 2) abdeckung_pct,
                   coalesce(i.frei_s, 0) frei_s, coalesce(i.belegt_s, 0) belegt_s, coalesce(i.ladend_s, 0) ladend_s,
                   coalesce(i.ausser_betrieb_s, 0) ausser_betrieb_s, coalesce(i.unbekannt_s, 0) unbekannt_s,
                   i.erfasst_s, i.luecke_s, {tag_s} tag_s, i.n_statuswechsel, {ts_sql(d1)} <= {ts_sql(self.stand)} tag_abgeschlossen
            FROM i LEFT JOIN l USING (betreiber, point_id)
            LEFT JOIN zuordnung z USING (betreiber, point_id)
            LEFT JOIN lp k USING (betreiber, point_id)
            LEFT JOIN bz b USING (betreiber, point_id)
            ORDER BY i.betreiber, i.point_id""", self.part("agg_tag_ladepunkt", "datum", d))

    def build_monat(self, monat: str) -> int:
        tage = [p for k, p in self.parts("agg_tag_ladepunkt").items() if k.startswith(monat)]
        lvs = [p for k, p in self.parts("fct_ladevorgang").items() if k.startswith(monat)]
        if not tage:
            return 0
        lv_sql = (f"SELECT * RENAME (quelle AS betreiber) FROM read_parquet({lst(lvs)})" if lvs else
                  "SELECT NULL::VARCHAR betreiber, NULL::VARCHAR point_id, NULL::BOOLEAN plausibel, NULL::DOUBLE dauer_min WHERE false")
        return self.write(f"""
            WITH t AS (SELECT betreiber, point_id, any_value(master_id) master_id, bool_or(ist_statusquelle) ist_statusquelle,
                              arg_max(betreiber_id, datum) betreiber_id, arg_max(betreiber_name, datum) betreiber_name,
                              any_value(ladepunkt_kategorie) ladepunkt_kategorie, any_value(current_type) current_type,
                              count(*) n_tage, sum(n_ladevorgaenge) n_ladevorgaenge, sum(n_unplausibel) n_unplausibel,
                              sum(ladezeit_h) ladezeit_h, sum(frei_s) frei_s, sum(belegt_s) belegt_s, sum(ladend_s) ladend_s,
                              sum(ausser_betrieb_s) ausser_betrieb_s, sum(unbekannt_s) unbekannt_s,
                              sum(erfasst_s) erfasst_s, sum(luecke_s) luecke_s, sum(tag_s) zeit_s
                       FROM (SELECT * RENAME (quelle AS betreiber) FROM read_parquet({lst(tage)})) GROUP BY ALL),
                 l AS (SELECT betreiber, point_id, avg(dauer_min) dauer_mittel_min, median(dauer_min) dauer_median_min
                       FROM ({lv_sql}) WHERE plausibel GROUP BY ALL)
            SELECT '{monat}' monat, t.master_id, t.ist_statusquelle, t.betreiber quelle, t.point_id,
                   t.betreiber_id, t.betreiber_name, t.ladepunkt_kategorie,
                   t.current_type, t.n_tage,
                   t.n_ladevorgaenge, t.n_unplausibel, l.dauer_mittel_min, l.dauer_median_min, t.ladezeit_h,
                   round(100 * t.belegt_s / nullif(t.frei_s + t.belegt_s, 0), 2) auslastung_pct,
                   round(100 * t.ladend_s / nullif(t.frei_s + t.belegt_s, 0), 2) ladend_pct,
                   round(t.ausser_betrieb_s / 3600, 2) ausfall_h, round(t.unbekannt_s / 3600, 2) unbekannt_h,
                   round(100 * (t.erfasst_s - t.luecke_s) / t.zeit_s, 2) abdeckung_pct,
                   t.frei_s, t.belegt_s, t.ladend_s, t.ausser_betrieb_s, t.unbekannt_s, t.erfasst_s, t.luecke_s, t.zeit_s
            FROM t LEFT JOIN l USING (betreiber, point_id) ORDER BY t.betreiber, t.point_id""",
                          self.part("agg_monat_ladepunkt", "monat", monat))

    # ------------------------------------------------------------ 6. Bestand, Preise je Monat
    def build_monate_tabelle(self):
        ST = ts_sql(self.stand)
        self.q(f"""CREATE OR REPLACE TEMP TABLE monate AS
            WITH r AS (SELECT CAST(m AS DATE) monat FROM range(
                         date_trunc('month', (SELECT min(timezone('{TZ}', gueltig_von)) FROM dim_lp)),
                         date_trunc('month', timezone('{TZ}', {ST})) + INTERVAL 1 MONTH, INTERVAL 1 MONTH) t(m))
            SELECT monat, strftime(monat, '%Y-%m') monat_txt,
                   least(timezone('{TZ}', CAST(monat + INTERVAL 1 MONTH AS TIMESTAMP)), {ST}) stichtag FROM r""")

    def build_bestand(self) -> int:
        self.q("""CREATE OR REPLACE TEMP TABLE bestand_v AS
            SELECT DISTINCT m.monat, z.master_id FROM monate m
            JOIN dim_lp l ON l.gueltig_von <= m.stichtag AND (l.gueltig_bis IS NULL OR l.gueltig_bis > m.stichtag)
            JOIN zuordnung z USING (betreiber, point_id)""")
        return self.write("""
            WITH v AS (SELECT b.*, ma.betreiber FROM bestand_v b JOIN master ma USING (master_id)),
                 vp AS (SELECT CAST(monat + INTERVAL 1 MONTH AS DATE) monat, master_id, betreiber FROM v),
                 basis AS (SELECT DISTINCT monat, betreiber FROM vp),       -- Betreiber war im Vormonat schon erfasst
                 zu AS (SELECT v.monat, v.master_id FROM v SEMI JOIN basis USING (monat, betreiber)
                        ANTI JOIN vp USING (monat, master_id)),
                 ab AS (SELECT vp.monat, vp.master_id FROM vp SEMI JOIN monate USING (monat) ANTI JOIN v USING (monat, master_id)),
                 alle AS (SELECT monat, master_id, 1 bestand, 0 zugang, 0 abgang FROM v
                          UNION ALL SELECT monat, master_id, 0, 1, 0 FROM zu
                          UNION ALL SELECT monat, master_id, 0, 0, 1 FROM ab)
            SELECT m.monat_txt monat, m.stichtag, ma.betreiber quelle, ma.betreiber_id, ma.betreiber_name,
                   coalesce(ma.bundesland, 'unbekannt') bundesland, ma.ladepunkt_kategorie,
                   CAST(sum(a.bestand) AS INTEGER) ladepunkte,
                   CAST(coalesce(sum(a.bestand) FILTER (WHERE ma.current_type = 'ac'), 0) AS INTEGER) ac,
                   CAST(coalesce(sum(a.bestand) FILTER (WHERE ma.current_type = 'dc'), 0) AS INTEGER) dc,
                   round(sum(a.bestand * coalesce(ma.max_power_kw, 0)), 1) leistung_kw,
                   CAST(coalesce(sum(a.bestand) FILTER (WHERE list_contains(string_split(ma.connectors, ','), 'iec62196T2')), 0) AS INTEGER) typ2,
                   CAST(coalesce(sum(a.bestand) FILTER (WHERE ma.connectors LIKE '%COMBO%'), 0) AS INTEGER) ccs,
                   CAST(coalesce(sum(a.bestand) FILTER (WHERE list_contains(string_split(ma.connectors, ','), 'chademo')), 0) AS INTEGER) chademo,
                   CAST(coalesce(sum(a.bestand) FILTER (WHERE list_contains(string_split(ma.connectors, ','), 'domesticF')), 0) AS INTEGER) schuko,
                   CAST(sum(a.zugang) AS INTEGER) zugaenge, CAST(sum(a.abgang) AS INTEGER) abgaenge
            FROM alle a JOIN master ma USING (master_id) JOIN monate m USING (monat)
            GROUP BY ALL ORDER BY monat, quelle, betreiber_name, betreiber_id, bundesland, ladepunkt_kategorie""",
                          self.gold / "agg_bestand_monat.parquet")

    def build_preis_monat(self) -> int:
        # Preis je realem Ladepunkt zum Stichtag (12 Uhr Ortszeit), aus Stammquelle, sonst Statusquelle
        self.q("""CREATE OR REPLACE TEMP TABLE pm_in AS
            SELECT row_number() OVER () id, b.monat, b.master_id, ma.betreiber, ma.point_id, ma.status_betreiber,
                   ma.status_point_id, ma.betreiber_id, ma.betreiber_name, ma.ladepunkt_kategorie, m.stichtag t,
                   TIME '12:00' t_tag
            FROM bestand_v b JOIN master ma USING (master_id) JOIN monate m USING (monat)""")
        self.preise_zu("(SELECT id, betreiber, point_id, t, t_tag FROM pm_in)", "pm_a")
        self.preise_zu("(SELECT id, status_betreiber betreiber, status_point_id point_id, t, t_tag FROM pm_in "
                       "WHERE status_betreiber IS NOT NULL)", "pm_b")
        return self.write("""
            WITH p AS (SELECT i.*, CASE WHEN a.preis_quelle IS NOT NULL THEN a.kwh_preis ELSE b.kwh_preis END kwh_preis,
                              CASE WHEN a.preis_quelle IS NOT NULL THEN a.minuten_preis ELSE b.minuten_preis END minuten_preis,
                              CASE WHEN a.preis_quelle IS NOT NULL THEN a.blockier_preis ELSE b.blockier_preis END blockier_preis,
                              CASE WHEN a.preis_quelle IS NOT NULL THEN a.blockier_ab_min ELSE b.blockier_ab_min END blockier_ab_min,
                              CASE WHEN a.preis_quelle IS NOT NULL THEN a.grundpreis ELSE b.grundpreis END grundpreis,
                              CASE WHEN a.preis_quelle IS NOT NULL THEN a.tageszeitabhaengig ELSE b.tageszeitabhaengig END tageszeit,
                              coalesce(a.preis_quelle, b.preis_quelle) IS NOT NULL hat_preis
                       FROM pm_in i LEFT JOIN pm_a a USING (id) LEFT JOIN pm_b b USING (id)),
                 wechsel AS (   -- Preisänderungen (nicht der erste bekannte Preis) je Ladepunkt und Monat
                    SELECT m.monat, z.master_id, count(*) n FROM
                        (SELECT * FROM (
                            SELECT quelle, betreiber, point_id, gueltig_ab, sig,
                                   lag(sig) OVER (PARTITION BY quelle, betreiber, point_id ORDER BY gueltig_ab) vorher
                            FROM pz_sig) WHERE vorher IS NOT NULL AND sig <> vorher) w
                    JOIN zuordnung z USING (betreiber, point_id)
                    JOIN monate m ON CAST(date_trunc('month', timezone('Europe/Berlin', w.gueltig_ab)) AS DATE) = m.monat
                    GROUP BY ALL),
                 g AS (SELECT p.monat, p.betreiber, p.betreiber_id, p.betreiber_name, p.ladepunkt_kategorie, count(*) ladepunkte,
                              count(*) FILTER (WHERE hat_preis) mit_preis,
                              median(kwh_preis) kwh_median, min(kwh_preis) kwh_min, max(kwh_preis) kwh_max,
                              round(100.0 * count(*) FILTER (WHERE minuten_preis > 0) / nullif(count(*) FILTER (WHERE hat_preis), 0), 1)
                                  minutenpreis_anteil_pct,
                              median(minuten_preis) FILTER (WHERE minuten_preis > 0) minutenpreis_median,
                              round(100.0 * count(blockier_preis) / nullif(count(*) FILTER (WHERE hat_preis), 0), 1)
                                  blockier_anteil_pct,
                              median(blockier_preis) blockier_median, median(blockier_ab_min) blockier_ab_min_median,
                              median(grundpreis) FILTER (WHERE grundpreis > 0) grundpreis_median,
                              round(100.0 * count(*) FILTER (WHERE tageszeit) / nullif(count(*) FILTER (WHERE hat_preis), 0), 1)
                                  tageszeit_anteil_pct,
                              CAST(coalesce(sum(w.n), 0) AS INTEGER) preisaenderungen
                       FROM p LEFT JOIN wechsel w USING (monat, master_id) GROUP BY ALL)
            SELECT m.monat_txt monat, m.stichtag, g.* EXCLUDE (monat) RENAME (betreiber AS quelle),
                   g.kwh_median - lag(g.kwh_median) OVER (PARTITION BY g.betreiber, g.betreiber_id, g.betreiber_name,
                                                          g.ladepunkt_kategorie ORDER BY g.monat) kwh_median_aenderung
            FROM g JOIN monate m USING (monat)
            ORDER BY 1, g.betreiber, g.betreiber_name, g.betreiber_id, g.ladepunkt_kategorie""",
                          self.gold / "agg_preis_monat.parquet")

    # ------------------------------------------------------------ Ablauf
    def run(self, rebuild: bool = False, tage: int = TAGE):
        t0 = time.monotonic()
        if rebuild:
            for t in ("fct_status_intervall", "fct_ladevorgang", "agg_tag_ladepunkt", "agg_monat_ladepunkt"):
                shutil.rmtree(self.gold / t, ignore_errors=True)
        files = self.file_index()
        if not files:
            self.log("keine status_events")
            return
        self.stand = datetime.fromtimestamp(max(f[3] for f in files), timezone.utc)
        self.build_abos()
        self.build_master()
        self.load_preise()

        heute = self.local_date(self.stand)
        erster = self.q("SELECT epoch(min(abostart)) FROM abos").fetchone()[0]
        if erster is None:
            self.log("noch kein Abo mit Daten")
            return
        erster = self.local_date(datetime.fromtimestamp(erster, timezone.utc))
        vorhanden = sorted(date.fromisoformat(k) for k in self.parts("fct_status_intervall"))
        start = heute - timedelta(days=tage - 1)
        if vorhanden:
            start = min(start, vorhanden[-1] + timedelta(days=1))
        start = max(start, erster) if vorhanden else erster
        days = [start + timedelta(days=i) for i in range((heute - start).days + 1)]

        n_iv = sum(self.build_intervalle(d, files) for d in days)
        n_lv = n_tag = 0
        for i in range(0, len(days), 7):  # Ladevorgänge blockweise (beim Neuaufbau viele Tage)
            n_lv += self.build_ladevorgaenge(days[i:i + 7])
        for d in days:
            n_tag += self.build_tag(d)
        monate = sorted({d.strftime("%Y-%m") for d in days})
        n_mon = sum(self.build_monat(m) for m in monate)
        self.build_monate_tabelle()
        n_best = self.build_bestand()
        n_preis = self.build_preis_monat()
        self.log(f"gold: Stand {self.stand:%Y-%m-%d %H:%M} UTC, Tage {days[0]}..{days[-1]}: {n_iv} Intervalle, "
                 f"{n_lv} Ladevorgänge, {n_tag} Tageszeilen, {n_mon} Monatszeilen ({', '.join(monate)}); "
                 f"agg_bestand_monat {n_best}, agg_preis_monat {n_preis} Zeilen; {time.monotonic() - t0:.0f}s")
        self.alte_namen_entfernen()

    def alte_namen_entfernen(self):
        """Tabellen unter den Namen bis 30.11.2026 löschen (ersetzt durch dim_/fct_/agg_/map_)."""
        weg = []
        for name in ALTE_NAMEN:
            p = self.gold / name
            if p.is_dir():
                shutil.rmtree(p)
            elif p.exists():
                p.unlink()
            else:
                continue
            weg.append(name)
        if weg:
            self.log(f"alte Tabellennamen entfernt: {', '.join(weg)}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--tage", type=int, default=TAGE)
    ap.add_argument("--silver", type=Path, default=BASE / "db" / "2_silver")
    ap.add_argument("--abrufe", type=Path, default=BASE / "db" / "1_bronze" / "abrufe")
    ap.add_argument("--gold", type=Path, default=BASE / "db" / "3_gold")
    ap.add_argument("--config", type=Path, default=CONFIG)
    a = ap.parse_args()
    Gold(a.silver, a.abrufe, a.gold, a.config, log=lambda m: print(m, flush=True)).run(a.rebuild, a.tage)
    return 0


if __name__ == "__main__":
    sys.exit(main())
