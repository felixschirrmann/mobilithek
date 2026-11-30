# Mobilithek – AFIR-Ladedaten auswerten

Sammelt die nach AFIR veröffentlichten Daten öffentlicher Ladepunkte aus der
[Mobilithek](https://mobilithek.info) und leitet daraus **Ladevorgänge, Ladedauer, Auslastung, Bestand und
Preise** ab – je Ladepunkt, Tag und Monat, gegliedert nach Betreiber, Bundesland und Leistungsklasse.

## Ablauf

```
Mobilithek ──jede Minute──▶ Sammler ──▶ 1_bronze ──alle 15 min──▶ Parser ──▶ 2_silver ──▶ 3_gold
            (Abos, Zertifikat)          Rohdaten                             Tabellen      Auswertungen
```

Gespeichert wird dateibasiert nach dem Medallion-Muster: Parquet-Dateien, abgefragt mit DuckDB, ohne
Datenbankserver.

| Schicht | Inhalt |
|---|---|
| `1_bronze` | Rohantworten der Mobilithek, unverändert, plus Abrufprotokoll (Grundlage der Lückenerkennung) |
| `2_silver` | Stammdaten (Standort, Säule, Ladepunkt, Preise) mit Gültigkeitszeitraum; dynamisch nur Statusänderungen |
| `3_gold` | `dim_` Stammdaten (Ladepunkt, Betreiber, Abo), `fct_` Ereignisse (Statusintervalle, Ladevorgänge, Abruflücken), `agg_` Tages-/Monatswerte je Ladepunkt, Bestand und Preise je Monat, `map_` Zuordnung der Angebote zu realen Ladepunkten |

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
- **Preise:** zum Beginn des Ladevorgangs gültiger kWh- und Minutenpreis; Blockiergebühren getrennt.

## Ordner

```
config/config.example.toml   Vorlage: Abruf-Einstellungen und Abos
db/SCHEMA.md                 Datenmodell und Regeln
etl/extract/                 Sammler (collector.py), Abo-Import aus dem Mobilithek-Protokoll
etl/transform/               parse_stat.py, parse_dyn.py (-> 2_silver), build_gold.py (-> 3_gold)
etl/ref/                     Kreis- und Landesgrenzen (NUTS 2024)
etl/tests/                   Tests mit synthetischen Daten
vm/                          Einrichtung auf einem Linux-Server (systemd-Dienst und -Timer)
scripts/                     Hilfsskripte für Windows (Passwort hinterlegen, geplante Aufgaben, Abgleich)
```

## Voraussetzungen

- Python 3.12, Pakete aus `vm/requirements.txt` (requests, cryptography, pyarrow, duckdb)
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

Der Sammler läuft dauerhaft; Parser und Auswertung laufen alle 15 Minuten über einen systemd-Timer.

## Bedienung

| Zweck | Befehl |
|---|---|
| Tests | `python etl/tests/test_parser.py`, `python -X utf8 etl/tests/test_gold.py` |
| Silver neu aufbauen | `python etl/transform/parse_stat.py --rebuild`, `python etl/transform/parse_dyn.py --rebuild` |
| Gold neu aufbauen | `python etl/transform/build_gold.py --rebuild` |
| Gold in einen anderen Ordner rechnen | `python etl/transform/build_gold.py --gold <Ordner>` |

Auswertungen lassen sich direkt mit DuckDB abfragen, zum Beispiel:

```sql
SELECT betreiber_name, ladepunkt_kategorie, count(*) AS ladevorgaenge, median(dauer_min) AS median_min
FROM 'db/3_gold/fct_ladevorgang/*/*.parquet'
WHERE plausibel AND ist_statusquelle
GROUP BY ALL ORDER BY ladevorgaenge DESC;
```

## Lizenz und Quellen

- Code: MIT-Lizenz (siehe `LICENSE`).
- Kreis- und Landesgrenzen in `etl/ref/`: abgeleitet aus Eurostat GISCO, NUTS 2024 (1:1 Mio.).
  © EuroGeographics bezüglich der Verwaltungsgrenzen.
- Ladedaten: Mobilithek (Datenangebote der jeweiligen Betreiber). Die Daten selbst sind nicht Teil dieses
  Repositorys; es gelten die Nutzungsbedingungen der einzelnen Angebote.
