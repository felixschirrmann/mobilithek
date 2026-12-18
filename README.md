# Mobilithek – AFIR-Ladedaten auswerten

Sammelt die nach AFIR veröffentlichten Daten öffentlicher Ladepunkte aus der
[Mobilithek](https://mobilithek.info) und leitet daraus **Ladevorgänge, Ladedauer, Auslastung, Bestand und
Preise** ab – je Ladepunkt, Tag und Monat, gegliedert nach Betreiber, Bundesland und Leistungsklasse.

## Datenstand

Stand 17.12.2026:

| | |
|---|---|
| Zeitraum | gesammelt wird seit dem 29.11.2026; erster vollständiger Tag ist der 30.11.2026 |
| Ladepunkte | rund 209.500 aktuell gemeldete, davon 204.600 mit Statusmeldungen |
| Betreiber | rund 1.800, aus 45 Datenangeboten der Mobilithek |
| Ladevorgänge | rund 4,8 Millionen |

- **Keine älteren Daten:** Die Mobilithek liefert nur aktuelle Meldungen. Der erste vollständige Monat ist Dezember 2026.
- **Bekannte Lücke:** Einige Betreiber veröffentlichen schneller, als der Collector abrufen kann. Ein Teil ihrer
  Meldungen fehlt; Statuszeiten und Ladevorgänge sind für sie unzuverlässig.

## Ablauf

```
                          ┌───────────────────────── Server (läuft immer) ──────────────────────────┐
Mobilithek ─jede Minute─▶ Collector ─▶ 1_bronze ─alle 15 min─▶ Parser ─▶ 2_silver ─▶ Gold (dbt) ─▶ 3_gold
(Abos, Zertifikat)                        │ täglich
                                          └─▶ Tagesarchive ─▶ Aufräumen (lose Pakete 3 Tage, Archive 60 Tage)
                          └────────────────────────────────┬────────────────────────────────────────┘
                                                Sync (optional): Kopie auf einem zweiten Rechner
```

| Schritt | Programm | Takt | Dauer (≈ 194.000 Pakete/Tag) |
|---|---|---|---|
| Collector | `etl/extract/collector.py` | jede Minute | ≤ 50 s |
| Parser | `etl/transform/parse_stat.py`, `parse_dyn.py` | alle 15 min | ≈ 50 s |
| Gold (dbt) | `etl/transform/build_gold_dbt.py` → `etl/gold_dbt` | direkt danach | ≈ 45 s (Neuaufbau ≈ 1,5 min je 3 Tage) |
| Tagesarchiv + Aufräumen | `vm/tagesarchiv.py`, `vm/rohdaten_aufraeumen.sh` | täglich 00:30 UTC | ≈ 1–2 min |
| Sync zur Kopie | `scripts/sync_vm.py` | alle 30 min, wenn die Kopie läuft | 1 min; nach einer Woche Pause ≈ 10–15 min |

Gespeichert wird dateibasiert nach dem Medallion-Muster: Parquet-Dateien, abgefragt mit DuckDB, ohne
Datenbankserver.

| Schicht | Inhalt |
|---|---|
| `1_bronze` | Rohantworten der Mobilithek, unverändert (`pakete/`: lose der letzten Tage, `archiv/`: eine tar-Datei je Abo und Tag), plus Abrufprotokoll (Grundlage der Lückenerkennung) |
| `2_silver` | Stammdaten (Standort, Säule, Ladepunkt, Preise) mit Gültigkeitszeitraum; dynamisch nur Statusänderungen |
| `3_gold` | `dim_` Stammdaten (Ladepunkt, Betreiber, Abo), `fct_` Ereignisse (Statusintervalle, Ladevorgänge, Preisverlauf, Abruflücken), `agg_` Tages-/Monatswerte je Ladepunkt, Bestand und Preise je Monat, `map_` Zuordnung der Angebote zu realen Ladepunkten |

Regeln und Tabellenaufbau stehen in [`db/SCHEMA.md`](db/SCHEMA.md), unter anderem:

- **Ladevorgang:** zusammenhängende Folge der Status `charging`/`occupied`; kurze Wechsel unter 2 Minuten
  werden überbrückt. Plausibel bei 2 Minuten bis 24 Stunden und ohne Abruflücke über 60 Minuten.
- **Dubletten:** Ladepunkte, die direkt und über Sammelanbieter gemeldet werden, werden über die EVSE-ID
  zusammengeführt; der Betreiber hat Vorrang.
- **Bundesland/Kreis:** aus den Koordinaten (Punkt-in-Polygon gegen NUTS-3-Grenzen).
- **Betreiber:** `quelle` ist das Mobilithek-Angebot (z. B. ein Sammelanbieter), `betreiber_name` der tatsächliche
  Betreiber – bereinigt aus den Stammdaten, Sonderfälle in `etl/ref/betreiber_korrektur.csv`.
- **Ladepunkt-Kategorien:** Normalladepunkt (bis 22 kW), Schnellladepunkt (über 22 bis 149 kW),
  HPC 150–299 kW, HPC 300–349 kW, HPC ab 350 kW.
- **Preise:** zum Beginn des Ladevorgangs gültiger kWh- und Minutenpreis; Blockiergebühren getrennt, mit Beginn
  und Bezug (ab Ladebeginn, ab Ladeende oder je Minute ohne Laden) – auch, wenn der Anbieter sie nur im Hinweistext
  nennt, wie es das AFIR-DATEX-II-Profil der Mobilithek empfiehlt.
- **Gesamtstände:** Die regelmäßigen Gesamtstände der dyn-Feeds (Snapshots) korrigieren verpasste Änderungen;
  Ladepunkte, die darin fehlen, gelten ab dann als nicht gemeldet. `dim_abo` bewertet je Angebot, ob die
  Gesamtstände so oft kommen, wie das Profil es verlangt (spätestens alle 6 Stunden).

## Ordner

```
config/config.example.toml   Vorlage: Abruf-Einstellungen und Abos
db/SCHEMA.md                 Datenmodell und Regeln
etl/extract/                 Sammler (collector.py), Abo-Import aus dem Mobilithek-Protokoll
etl/transform/               parse_stat.py, parse_dyn.py (-> 2_silver), build_gold_dbt.py (-> 3_gold),
                             build_gold.py (Vorgänger ohne dbt, Rückfallweg)
etl/gold_dbt/                dbt-Projekt für 3_gold: je Tabelle eine SQL-Datei, Beschreibungen und Tests
etl/ref/                     Kreis- und Landesgrenzen (NUTS 2024)
etl/tests/                   Tests mit synthetischen Daten
vm/                          Linux-Server: Einrichtung, systemd-Dienst und -Timer, Tagesarchive, Aufräumen,
                             Dateiliste für den Sync
scripts/                     Windows: Sync zur Kopie (sync_vm.py), geplante Aufgaben, Passwort hinterlegen,
                             Spaltenabdeckung in SCHEMA.md (abdeckung_schema.py)
serve/                       Abfrage-Datenbank db/mobilithek.duckdb mit Views auf 3_gold und 2_silver (abfrage_db.py)
```

## Voraussetzungen

- Python 3.12, Pakete aus `vm/requirements.txt` (requests, cryptography, pyarrow, duckdb,
  dbt-duckdb)
- Eigener Mobilithek-Zugang mit Maschinenzertifikat (PKCS#12) und abonnierten AFIR-Datenangeboten
- Zertifikat unter `secrets/certificate.p12`; das Passwort wird nicht in Dateien im Klartext abgelegt
  (Linux: `systemd-creds`, Windows: DPAPI – siehe `vm/setup_passwort.sh`, `scripts/setup_passwort.ps1`)

## Einrichtung (Linux)

```bash
cp config/config.example.toml config/config.toml   # Abos eintragen
bash vm/install.sh                                  # Python-Umgebung, Dienste
bash vm/setup_passwort.sh                           # Zertifikatspasswort verschlüsselt hinterlegen
sudo systemctl start mobilithek-sammler
```

Der Collector läuft dauerhaft; Parser und Auswertung laufen alle 15 Minuten über einen systemd-Timer.
Täglich nach Mitternacht (UTC) packt `vm/tagesarchiv.py` jeden abgeschlossenen Tag je Abo in eine tar-Datei unter
`db/1_bronze/archiv/` (rund 80 Dateien statt 390.000 pro Tag). `vm/rohdaten_aufraeumen.sh` löscht danach lose Pakete
nach 3 Tagen (nur mit Archiv) und Archive nach 60 Tagen – Archive aber nur, wenn eine Kopie sie bereits abgeglichen
hat (Marke `db/1_bronze/_state/laptop_abgleich_ok`, gesetzt von `scripts/sync_vm.py`). Ohne Kopie wird nichts gelöscht.

## Kopie auf einem zweiten Rechner (optional)

`scripts/sync_vm.py` holt per SSH alle 30 Minuten den Stand des Servers: Tagesarchive (dort für immer aufbewahrt),
lose Pakete nur für den laufenden Tag, `2_silver` und `3_gold` als exakter Spiegel. Liegt ein Tagesarchiv vollständig
vor, löscht der Sync die losen Pakete dieses Tages auf der Kopie. Ziel-Server: Umgebungsvariable `MOBILITHEK_VM` oder
Datei `config/vm_host.txt` (`benutzer@host`, nicht im Repo).

## Bedienung

| Zweck | Befehl |
|---|---|
| Tests | `python etl/tests/test_parser.py`, `python -X utf8 etl/tests/test_gold.py --dbt` (ohne `--dbt`: Vorgänger build_gold.py) |
| Silver neu aufbauen | Parser-Timer anhalten, Archive entpacken (`for f in db/1_bronze/archiv/*/*/*.tar; do tar -xf "$f" -C db/1_bronze/pakete; done`), dann `python etl/transform/parse_stat.py --rebuild`, `python etl/transform/parse_dyn.py --rebuild` |
| Tagesarchive von Hand packen / Aufräumen probeweise | `python vm/tagesarchiv.py` / `PROBE=1 bash vm/rohdaten_aufraeumen.sh` |
| Gold neu aufbauen | `python etl/transform/build_gold_dbt.py --gold db/3_gold --rebuild` |
| Gold in einen anderen Ordner rechnen | `python etl/transform/build_gold_dbt.py --gold <Ordner> --arbeit <Ordner>/gold.duckdb` |
| Gold-Doku (Tabellen, Spalten, Abhängigkeiten) | `db/3_gold/_doku/gold_doku.html` im Browser öffnen |
| Zwei Gold-Stände vergleichen | `python -X utf8 validation/vergleich_gold.py <alt> <neu>` |
| Abfrage-Datenbank (Views auf 3_gold und 2_silver, keine Daten) | `python serve/abfrage_db.py`, danach `db/mobilithek.duckdb` öffnen (DuckDB, DBeaver …) und z. B. `FROM agg_tag_ladepunkt` bzw. `FROM silver_status_events`; legt der Sync automatisch an |

Auswertungen lassen sich direkt mit DuckDB abfragen, zum Beispiel:

```sql
SELECT betreiber_name, ladepunkt_kategorie, count(*) AS ladevorgaenge, median(dauer_min) AS median_min
FROM 'db/3_gold/fct_ladevorgang/*/*.parquet'
WHERE plausibel AND ist_statusquelle
GROUP BY ALL ORDER BY ladevorgaenge DESC;
```

## Lizenz und Quellen

- Code: MIT-Lizenz (siehe `LICENSE`). Die Lizenz gilt nur für den Quellcode; für die verarbeiteten Daten
  gelten die Bedingungen der jeweiligen Datenquellen (siehe unten).
- Kreis- und Landesgrenzen in `etl/ref/`: abgeleitet aus Eurostat GISCO, NUTS 2024 (1:1 Mio.).
  © EuroGeographics bezüglich der Verwaltungsgrenzen.
- Einwohner je Kreis in `etl/ref/einwohner_nuts3_de.csv`: Eurostat, Datensatz `demo_r_pjanaggr3` (Bevölkerung am
  1. Januar nach NUTS-3-Regionen), © Europäische Union; erzeugt mit `etl/ref/make_einwohner_ref.py`.
- Ladedaten: Mobilithek (Datenangebote der jeweiligen Betreiber). Die Daten selbst sind nicht Teil dieses
  Repositorys; es gelten die Nutzungsbedingungen der einzelnen Angebote.
