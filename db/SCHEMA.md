# Datenmodell – Mobilithek AFIR-Ladedaten

**Status: v2 freigegeben** · 29.11.2026, 15:45 Uhr · 3_gold ergänzt 30.11.2026 · Betreiber (4.9) ergänzt 30.11.2026 abends · Preisverlauf `fct_preis`, Zugangshinweis (4.7, 4.10) 1.12.2026

Grundlage: Bestandsaufnahme aller bisher gelieferten Rohdaten
- statisch: 43 Betreiber, Vollbestände mit zusammen 74.076 Standorten, 94.864 Säulen, 202.336 Ladepunkten
- dynamisch: 38 Betreiber, 7.354 Pakete, rund 528.000 Statusmeldungen (ca. 1 Stunde)
- noch ohne Daten: evry (dyn/stat), k_u_l_rudnick_stat, parklade (HTTP 404), 17 beantragte Abos

Legende: ✅ in echten Daten belegt (Zahl = Betreiber, die das Feld füllen) · ⚠️ Annahme · ❓ Entscheidung offen

---

## 1. Speicherform und Schichten

Kein Datenbankserver. Tabellen als Parquet-Dateien, Abfragen mit DuckDB.

```
db/1_bronze/   Rohdaten, unverändert – Quelle für jeden Neuaufbau
  pakete/<abo>/JJJJ/MM/TT/*.json.gz   Datenpakete (+ .meta.json), lose nur die letzten Tage
  archiv/<abo>/JJJJ/<abo>_JJJJMMTT.tar  Tagesarchive (ab 1.12.2026; vor einem Neuaufbau nach pakete/ entpacken)
  abrufe/polls.csv                    Abrufprotokoll
  _state/                             ETag je Abo, letzte gültige Konfiguration
db/2_silver/   bereinigt und typisiert, ein Ordner je Tabelle, jederzeit aus 1_bronze neu erzeugbar
db/3_gold/     Auswertungen, ein Ordner je Tabelle
```

Datenfluss und Tabellenabhängigkeiten (Gold-Abhängigkeiten laut dbt-Manifest). Gestrichelt: Konfiguration und
Referenzdaten sowie die dbt-Zwischenschritte (`int_…`), die nur in der Arbeits-DB `db/_dbt/gold.duckdb` liegen.
Das Diagramm ist Mermaid: GitHub zeigt es als Grafik, die VS-Code-Vorschau mit der Erweiterung
„Markdown Preview Mermaid Support“.

```mermaid
flowchart LR
  subgraph B["1_bronze"]
    polls["abrufe/polls*.csv"]
    dyn["pakete/*_dyn"]
    stat["pakete/*_stat"]
  end
  cfg[/"config.toml"/]
  ref[/"etl/ref: NUTS, Korrekturen"/]
  subgraph S["2_silver"]
    ev["status_events"]
    sd["dim_standort"]
    st["dim_station"]
    slp["dim_ladepunkt"]
    pr["preise"]
  end
  subgraph I["dbt-Zwischenschritte"]
    iabo(["int_abo"])
    ilp(["int_lp … int_master<br/>realer Ladepunkt"])
    imon(["int_monate, int_bestand"])
    ipr(["int_preis_zeile, int_preis_stand"])
  end
  subgraph G["3_gold"]
    abo["dim_abo"]
    lue["fct_abruf_luecke"]
    si["fct_status_intervall"]
    lv["fct_ladevorgang"]
    tag["agg_tag_ladepunkt"]
    mon["agg_monat_ladepunkt"]
    glp["dim_ladepunkt"]
    map["map_ladepunkt_zuordnung"]
    betr["dim_betreiber"]
    fp["fct_preis"]
    pm["agg_preis_monat"]
    best["agg_bestand_monat"]
  end
  dyn -- parse_dyn --> ev
  dyn -- parse_dyn --> pr
  stat -- parse_stat --> sd & st & slp & pr
  polls --> iabo
  cfg --> iabo
  polls -- direkt --> lue
  sd & st & slp --> ilp
  ref --> ilp
  iabo --> ilp
  slp --> imon
  ilp --> imon
  pr --> ipr
  ev -- "direkt, je Tag" --> si
  iabo --> abo & si & lv
  ilp --> si & lv & tag & glp & map & betr & fp & pm & best
  ipr --> lv & fp
  imon --> pm & best
  lue --> si
  si --> lv & tag
  lv --> tag & mon
  tag --> mon
  fp --> pm
  classDef neben stroke-dasharray: 5 4
  class cfg,ref,iabo,ilp,imon,ipr neben
```

Kurz: **Bestand und Stammdaten** in Gold kommen aus stat, **Status, Ladevorgänge und Auslastung** aus dyn (mit
Merkmalen aus stat), **Preise** aus beiden (dyn vor stat). Fast alles läuft über den realen Ladepunkt (`int_master`,
`master_id`); nur `fct_status_intervall` (Silver `status_events`) und `fct_abruf_luecke` (Abrufprotokoll) lesen ihre
Quelle direkt. Herkunft je Gold-Tabelle: Abschnitt 6.

## 2. Befunde, die das Schema bestimmen

| # | Befund | Folge für das Schema |
|---|---|---|
| 1 | Hülle uneinheitlich: stat immer `payload`; dyn meist `messageContainer.payload[]`, bei manchen direkt `payload` ✅ | Parser sucht die Publikation generisch |
| 2 | Dyn-Meldungen verweisen nur per UUID auf Ladepunkte; **alle** dyn-UUIDs finden sich in den Stammdaten **desselben** Betreibers ✅ 38/38 | Join `status_events` → `dim_ladepunkt` über (`betreiber`, `point_id`) |
| 3 | Dyn = nur Änderungen (deltaPull), stat = Vollbestand ✅ | Stat: jedes Paket ist ein Schnappschuss; dyn: Anfangsstatus je Ladepunkt unbekannt bis zur ersten Meldung |
| 4 | 12 verschiedene Statuswerte ✅ (siehe 4.1) | Zuordnung zu 4 Kategorien |
| 5 | Zusätzliche Statusfelder: `operationStatus` (19), `openingStatus` (17), Ladeleistung/Restzeit (3) ✅ | eigene, optionale Spalten |
| 6 | Preise vielfältig: pro kWh, pro Minute (oft erst **ab Minute X** = Blockiergebühr), Grundpreis, Pauschale, Preisdeckel ✅ | Tabelle `preise` mit `from_minute`, `to_minute`, `price_cap` |
| 7 | Preise stehen beim Ladepunkt (33), bei der Säule (7) oder als Verweis auf einen Tarif (6) ✅ | Parser löst alle drei Varianten auf einen Ladepunkt auf |
| 8 | Adresse/Koordinaten an verschiedenen Stellen: Standort oder Säule, mit/ohne `FacilityLocation`, `coordinatesForDisplay` oder `pointByCoordinates` ✅ | Parser prüft alle Pfade; Säule überschreibt Standort |
| 9 | EVSE-ID bei 37 von 43 Betreibern ✅; 146.447 verschiedene EVSE-IDs, davon **1.889 (1 %) in mehreren Angeboten** (v. a. Eco-Movement + vaylens) | `dim_ladepunkt` führt Dubletten zusammen; Ladepunkte ohne EVSE-ID bleiben je Betreiber eindeutig |
| 10 | Zahlen und Wahrheitswerte kommen teils als Text (`"150000"`, `"True"`) ✅ | beim Parsen typisieren |
| 11 | Stammdaten ändern sich etwa täglich (Last-Modified 27.–29.11.) ✅ | Verlauf speichern (siehe 4.2) |

---

## 3. Tabellen 2_silver

Gemeinsame Spalten aller silver-Tabellen:
`sub` (Abo-Name) · `betreiber` (Abo-Name ohne `_dyn`/`_stat`) · `source_file` · `fetched_utc`

### 3.1 `status_events` (dyn) – eine Zeile je gemeldetem Ladepunkt-Status
Duplikatschlüssel: (`betreiber`, `point_id`, `last_updated`, `status`)

| Spalte | Typ | Quelle (refillPointStatus …) | |
|---|---|---|---|
| publication_time | TIMESTAMPTZ | publicationTime | ✅ 38 |
| operator_bna | VARCHAR | publicationCreator.nationalIdentifier | ✅ |
| site_id, station_id | VARCHAR | …SiteStatus/StationStatus.reference.idG | ✅ 38 |
| point_id | VARCHAR | reference.idG | ✅ 38 |
| status | VARCHAR | status.value (Originalwert) | ✅ 38 |
| status_kategorie | VARCHAR | abgeleitet, siehe 4.1 | |
| operation_status | VARCHAR | operationStatus.value | ✅ 19 |
| opening_status | VARCHAR | openingStatus.value | ✅ 17 |
| last_updated | TIMESTAMPTZ | lastUpdated (Zeitpunkt der Änderung) | ✅ 36 – fehlt er, gilt publication_time |
| current_power_kw | DOUBLE | currentChargingPower / 1000 | ✅ 3 |
| remaining_min | DOUBLE | remainingChargingTime | ✅ 2 |
| status_text | VARCHAR | statusDescription | ✅ 2 |

### 3.2 `preise` (dyn und stat) – eine Zeile je Preisbestandteil
Duplikatschlüssel: (`betreiber`, `point_id`, `rate_id`, `rate_last_updated`, `price_type`, `from_minute`)

| Spalte | Typ | Quelle (energyRate / energyRateUpdate …) | |
|---|---|---|---|
| quelle | VARCHAR | `stat` oder `dyn` | |
| point_id | VARCHAR | Ladepunkt (bei Säulen-Tarif: jeder Ladepunkt der Säule) | ✅ |
| rate_id | VARCHAR | idG / energyRateReference.idG | ✅ 33 |
| rate_last_updated | TIMESTAMPTZ | lastUpdated | ✅ 33 |
| rate_name | VARCHAR | rateName | ✅ 6 |
| rate_policy | VARCHAR | ratePolicy (z. B. adHoc) | ✅ 33 |
| currency | VARCHAR | applicableCurrency | ✅ 33 |
| price_type | VARCHAR | priceType: pricePerKWh · pricePerMinute · basePrice · flatRate · other | ✅ |
| value | DECIMAL(10,4) | value | ✅ 33 |
| tax_included | BOOLEAN | taxIncluded | ✅ 32 |
| tax_rate | DECIMAL(5,2) | taxRate | ✅ 30 |
| from_minute, to_minute | INTEGER | timeBasedApplicability (z. B. Minutenpreis ab Minute 240) | ✅ 24 / 5 |
| price_cap | DECIMAL(10,4) | priceCap | ✅ 15 |
| valid_from, valid_to | TIMESTAMPTZ | overallPeriod.overallStartTime/EndTime | ✅ 19 / 6 |
| time_from, time_to | TIME | recurringTimePeriodOfDay | ✅ 16 |
| days | VARCHAR | applicableDay, kommagetrennt | ✅ |
| payment_means | VARCHAR | payment.paymentMeans, kommagetrennt | ✅ 23 |
| price_note | VARCHAR | additionalInformation | ✅ 14 |

### 3.3 `dim_standort` (stat) – eine Zeile je Standort und Änderung
Schlüssel: (`betreiber`, `site_id`, `gueltig_von`)

| Spalte | Typ | Quelle (energyInfrastructureSite …) | |
|---|---|---|---|
| gueltig_von, gueltig_bis | TIMESTAMPTZ | publicationTime des Pakets, in dem die Fassung erstmals vorkam / in dem sie geändert wurde oder verschwand (NULL = aktuell) | |
| site_id | VARCHAR | idG | ✅ 43 |
| site_name | VARCHAR | name | ✅ 39 |
| site_type | VARCHAR | typeOfSite | ✅ 26 |
| brand | VARCHAR | brand | ✅ 15 |
| operator_id | VARCHAR | operator.externalIdentifier (z. B. DE\*EWE) | ✅ 27 |
| operator_name | VARCHAR | operator.name / legalName | ✅ 34 |
| owner_name | VARCHAR | owner.name | ✅ 23 |
| lat, lon | DOUBLE | coordinatesForDisplay oder pointByCoordinates | ✅ 35 |
| street | VARCHAR | addressLine (Straße + Hausnummer) | ✅ |
| postcode, city, country | VARCHAR | address | ✅ ~30 |
| nuts | VARCHAR | nutsArea.nutsCode | ✅ 3 (+14 auf Säulenebene) |
| opening_hours | VARCHAR | operatingHours: `24/7` oder Kurzform | ✅ |
| accessibility | VARCHAR | accessibility | ✅ 7 |
| last_updated | TIMESTAMPTZ | lastUpdated | ✅ 12 |

### 3.4 `dim_station` (stat) – eine Zeile je Ladesäule und Änderung
Schlüssel: (`betreiber`, `station_id`, `gueltig_von`)

| Spalte | Typ | Quelle (energyInfrastructureStation …) | |
|---|---|---|---|
| gueltig_von, gueltig_bis, site_id, station_id | | wie oben | ✅ 43 |
| bnetza_id | VARCHAR | externalIdentifier (stationIdBNetzA) | ✅ 8 |
| total_max_kw | DOUBLE | totalMaximumPower / 1000 | ✅ 43 |
| number_of_points | INTEGER | numberOfRefillPoints | ✅ 43 |
| auth_methods | VARCHAR | authenticationAndIdentificationMethods | ✅ 34 |
| parking_spaces | INTEGER | dedicatedParkingSpaces.numberOfSpaces | ✅ 27 |
| roofed, illuminated | BOOLEAN | amenities | ✅ 23 |
| vehicle_categories | VARCHAR | applicableForVehicles (z. B. m1, n1) | ✅ 18+ |
| lat, lon, street, postcode, city, nuts | | wie Standort, falls bei der Säule angegeben | ✅ 14 |

### 3.5 `dim_ladepunkt` (stat) – eine Zeile je Ladepunkt und Änderung
Schlüssel: (`betreiber`, `point_id`, `gueltig_von`)

| Spalte | Typ | Quelle (refillPoint …) | |
|---|---|---|---|
| gueltig_von, gueltig_bis, site_id, station_id, point_id | | | ✅ 43 |
| evse_id | VARCHAR | externalIdentifier (evseId) | ✅ 37 |
| current_type | VARCHAR | ac / dc | ✅ 43 |
| max_power_kw | DOUBLE | max(connector.maxPowerAtSocket) / 1000 | ✅ 43 |
| connectors | VARCHAR | connectorType, kommagetrennt | ✅ 43 |
| number_of_connectors | INTEGER | numberOfConnectors | ✅ 37 |
| voltage, max_current | DOUBLE | connector.voltage / maximumCurrent | ✅ 30 |
| charging_mode | VARCHAR | chargingMode | ✅ 21 |
| usage_type | VARCHAR | usageType | ✅ 26 |
| green_energy | BOOLEAN | electricEnergy.isGreenEnergy | ✅ 25 |
| smart_charging | VARCHAR | smartRechargingServices | ✅ 10 |
| last_updated | TIMESTAMPTZ | lastUpdated | ✅ 13 |

### 3.6 `abrufe` – Abrufprotokoll (aus polls.csv), unverändert ✅

---

## 4. Regeln

### 4.1 Status → Kategorie
| Kategorie | Werte (Anzahl Meldungen in 1 h) | |
|---|---|---|
| **frei** | available (314.713) | ✅ |
| **belegt** | charging (140.094), occupied (27.265), blocked (14.870), reserved (26) | ✅ entschieden |
| **außer Betrieb** | inoperative (6.792), unavailable (5.313), outOfOrder (5.222), faulted (1.356) | ✅ |
| **unbekannt** | unknown (11.020), removed (1.601), planned (12) | ✅ |

### 4.2 Stammdaten-Verlauf: nur Änderungen speichern ✅
Die Tabellen `dim_standort`, `dim_station`, `dim_ladepunkt` speichern je Objekt eine Zeile pro **Änderung**
mit `gueltig_von` / `gueltig_bis` (statt `stand`). Neue Zeile nur, wenn sich ein fachliches Feld ändert
(`last_updated`, `fetched_utc`, `source_file` zählen nicht). `gueltig_bis` = NULL → aktuell gültig.
Verschwindet ein Objekt aus dem Vollbestand, wird `gueltig_bis` gesetzt (= abgebaut/entfernt).
Ansichten `*_aktuell` zeigen den neuesten Stand; Abfrage „Stand am Tag X“ über `gueltig_von <= X < gueltig_bis`.
Umfang: ca. 200.000 Zeilen einmalig, danach nur Änderungen. Rohdaten bleiben in 1_bronze vollständig erhalten.

### 4.3 Dubletten (`dim_ladepunkt` in 3_gold)
✅ entschieden. Gleiche EVSE-ID in mehreren Angeboten → eine Zeile. Vorrang hat das Angebot des Betreibers selbst vor Sammelanbietern
(Eco-Movement, eRound, chargecloud, vaylens, e-clearing.net, Road Public Network). Die Kennzeichnung „Sammelanbieter“ steht
in `config.toml` (`aggregator = true`). Ladepunkte ohne EVSE-ID bleiben je Betreiber eigenständig.

### 4.4 Ladevorgang ✅ (geändert 30.11.2026)
Ein Ladevorgang ist eine **zusammenhängende Folge** von Zeiträumen mit Status `charging` oder `occupied`
(Beginn/Ende aus `last_updated`). Grund: `occupied` ist meist nur ein Zwischenstatus (2/3 kürzer als 2 min,
typisch Stecker rein → occupied → charging → occupied → available); jeder Zeitraum einzeln würde doppelt zählen.
- Unterbrechungen **unter 2 min** mit beliebigem anderem Status werden überbrückt (Zähler `n_ueberbrueckt`).
- `blocked` / `reserved` zählen als belegt (Auslastung), aber nicht als Ladevorgang.
- Plausibel: 2 min ≤ Dauer ≤ 24 h und keine Abruflücke > 60 min im Vorgang. Sonst `grund`:
  `zu_kurz`, `zu_lang`, `luecke`, `laeuft` (noch offen; offen und älter als 24 h → `zu_lang`).
- Läuft ein Vorgang schon vor dem Abostart, bleibt der echte Beginn aus `last_updated` erhalten
  (Kennzeichen `beginn_vor_abostart`), damit die Dauer stimmt. Gezählt wird er am Tag des Abostarts.

### 4.5 Abostart, Abruflücken, Datenabdeckung ✅
- **Abostart** je Betreiber = erster Abruf mit Daten (HTTP 200) seines dyn-Abos (`polls*.csv`). Einmal
  festgestellt, bleibt er in `3_gold/dim_abo.parquet` (auch wenn `polls.csv` später rotiert wird). Bezugspunkt ist
  das jeweilige Abo, kein festes Datum (wichtig für später freigeschaltete Abos).
- Die erste Meldung je Ladepunkt ist ein Anfangszustand („Status X seit …“), kein Verlauf. Statuszeiten
  (Auslastung) zählen erst **ab Abostart**.
- **Abruflücke** = mehr als 60 min ohne erfolgreichen Abruf (HTTP 200/204/304) eines dyn-Abos. Kürzere Lücken
  kosten keine Daten: Die Mobilithek puffert je Abo (geprüft an der Lücke 29.11. 13:53–13:56).
- **Datenabdeckung** = erfasste Zeit ohne Abruflücken / Länge des Tages (am laufenden Tag: bis zum Stand).
- Betreiber melden teils stark verspätet (EnBW, Tesla im Median ~105 min, Wirelane 10 % > 7 h) →
  die letzten 3 Tage werden bei jedem Lauf neu gerechnet.

### 4.6 Ladepunkt-Kategorie ✅ (Vorgabe 30.11.2026)
Nach Höchstleistung `max_power_kw`, in jeder gold-Tabelle mit Ladepunkten als Spalte `ladepunkt_kategorie`:

| Kategorie | Leistung |
|---|---|
| Normalladepunkt (bis 22 kW) | > 0 bis 22 kW |
| Schnellladepunkt (über 22 bis 149 kW) | > 22 bis < 150 kW |
| HPC 150-299 kW | 150 bis < 300 kW |
| HPC 300-349 kW | 300 bis < 350 kW |
| HPC ab 350 kW | ab 350 kW |
| unbekannt | Leistung fehlt oder 0 |

AC/DC steht zusätzlich in `current_type`.

### 4.7 Preise in 3_gold ✅
- Maßgeblich ist der Preis, der **zu Beginn** des Ladevorgangs galt (inkl. Tageszeit). `agg_preis_monat` nimmt den
  Preis zum Stichtag (Monatsende bzw. Stand) um 12 Uhr Ortszeit.
- dyn-Preis vor stat-Preis; gibt es zum Zeitpunkt noch keinen, gilt der erste bekannte.
- Mehrere passende Zeilen (z. B. je Zahlungsmittel) → günstigste.
- Getrennt ausgewiesen: `kwh_preis`, `minuten_preis` (ab Minute 0), `blockier_preis` + `blockier_ab_min`
  (Minutenpreis > 0 erst ab Minute X), `grundpreis` (basePrice/flatRate), `tageszeitabhaengig`.
- Preisänderung = anderer Inhalt (Art, Betrag, ab Minute, Tageszeit). Ein verschobenes `valid_from` allein zählt
  nicht (chargecloud veröffentlicht täglich neu, ohne den Preis zu ändern).

**Preisverlauf `fct_preis`** (ab 1.12.2026): je realem Ladepunkt Abschnitte `gueltig_von`–`gueltig_bis`
(leer = gilt noch), durchnummeriert mit `nr`.
- Preisquelle: die Stammquelle, wenn sie Preise liefert, sonst die Statusquelle (Spalte `quelle`).
- Werte wie oben (dyn vor stat, günstigste passende Zeile), Tageszeit 12 Uhr Ortszeit.
- Geprüft wird an jedem Zeitpunkt, an dem sich der Preis ändern kann: neuer Preisstand (dyn oder stat), Beginn oder
  Ende der Gültigkeit einer Preiszeile (`valid_from`/`valid_to`). Ein neuer Abschnitt beginnt nur, wenn sich
  kWh-, Minuten-, Blockier- oder Grundpreis, Blockier-Beginn oder `tageszeitabhaengig` ändern.
- `ist_aenderung` = echte Preisänderung: nicht der erste Abschnitt und Herkunft (dyn/stat) wie davor. Der einmalige
  Wechsel von stat zu dyn beim ersten dyn-Preis beginnt einen Abschnitt, zählt aber nicht – die Werte weichen dort oft
  nur in der Darstellung ab (vaylens: dyn meldet den Minutenpreis ohne „ab Minute 240“, stat mit).
- Vor dem ersten Abschnitt gilt der erste.
- `agg_preis_monat` nimmt je Ladepunkt den Abschnitt, der zum Stichtag galt; `preisaenderungen` = Abschnitte mit
  `ist_aenderung`, die im Monat beginnen, je realem Ladepunkt einmal (bis 1.12.2026: je Angebotszeile, also mit
  Dubletten bei Sammelanbietern – rund doppelt so viele).
- Beispiel echter Änderungen: edri setzt die Blockiergebühr im dyn-Feed abends auf 0 und morgens wieder auf 0,10 €.

### 4.8 Bundesland / Kreis ✅
Aus den Koordinaten (Säule vor Standort) per Punkt-in-Polygon gegen die NUTS-3-Grenzen 2024 (Eurostat GISCO,
1:1 Mio., `etl/ref/`, © EuroGeographics). Knapp außerhalb der Grenzlinie (Küste, Landesgrenze): Kreis des
nächsten zugeordneten Punkts bis ca. 5 km. Ersatz: gemeldeter NUTS-Code. Spalte `geo_quelle` zeigt den Weg.
Stand 30.11.2026: 99,96 % der aktiven Ladepunkte zugeordnet; der Rest hat Koordinaten im Ausland oder unsinnige Werte.

### 4.9 Quelle und Betreiber ✅ (30.11.2026)
Zwei verschiedene Dinge, in 3_gold getrennt benannt:

| Spalte | Bedeutung | Beispiel |
|---|---|---|
| `quelle` | Mobilithek-Angebot, aus dem die Daten stammen (in 2_silver heißt die Spalte `betreiber`) | `eco_movement`, `chargecloud`, `tesla` |
| `betreiber_id` | Betreiberkennung (Format `CC*XXX`) | `DE*WLN` |
| `betreiber_name` | einheitlicher Name des Betreibers | `Wirelane GmbH` |

Die Betreiberdaten stammen aus den **Stammdaten**. Die dyn-Daten enthalten keinen Betreiber je Ladepunkt, nur einen
Absender je Paket (`operator_bna`, bei Sammelanbietern der Dienstleister selbst). Jede Angebotszeile erhält den
Betreiber ihres realen Ladepunkts (Stammquelle in `dim_ladepunkt`), damit Dubletten bei Sammelanbietern
nicht einem anderen Betreiber zugerechnet werden.

**`betreiber_id`**, erste passende Regel (`betreiber_id_herkunft` im Master):
1. `evse`: die ersten 5 Zeichen der EVSE-ID (Land + 3 Zeichen, danach muss `E` folgen), z. B. `DE*WLN*E123` → `DE*WLN`
2. `point_id`: dasselbe aus der `point_id`, wenn das EVSE-Feld leer ist (EnBW, Tesla, chargecloud, Monta, EDRI)
3. `operator_id`: die gemeldete Betreiber-ID, wenn sie 5 Zeichen (`DEXXX`) oder 3 Zeichen hat (dann `DE` vorangestellt)

Achtung: Die Kennung gehört oft der **Plattform**, über die ein Betreiber seine Ladepunkte betreibt, nicht ihm
selbst. Unter `DE*ISE` laufen z. B. BMW, Envia und Stadtwerke Bielefeld, unter `AT*HTB` (has·to·be) 79 Firmen.
Umgekehrt hat ein Betreiber oft mehrere Kennungen (GETEC: 16). Für Auswertungen nach Betreiber deshalb
**`betreiber_name`** verwenden, `betreiber_id` dient der Nachvollziehbarkeit.

**`betreiber_name`**, erste passende Regel (`betreiber_name_quelle`):
1. `korrektur`: Regel aus `etl/ref/betreiber_korrektur.csv` (Betreiber-ID und/oder Namensmuster → Name;
   `{id}` im Namen wird durch die Betreiber-ID ersetzt). Die erste passende Zeile gilt.
2. `gemeldet`: gemeldeter `operator_name` (Station vor Standort). Schreibweisen, die sich nur in Groß-/Kleinschreibung,
   Leer- oder Satzzeichen unterscheiden, werden zusammengefasst; angezeigt wird die häufigste.
3. `id`: häufigster Name derselben Betreiber-ID, wenn kein Name gemeldet ist
4. `quelle`: Name des Mobilithek-Angebots

Korrekturen Stand 30.11.2026: Volkswagen Group Charging (`DE*GCE`, meldet je Ladepunkt den Parkplatz als Namen,
über 4.000 Varianten), ALDI (Ortsangabe im Namen), Ladenetz (meldet als `operator_name` nur den Verbundnamen; seit
1.12.2026 gilt der gemeldete `owner_name`, z. B. `Stadtwerke Düsseldorf AG`, Platzhalter `{owner}` in der CSV; ohne
`owner_name` Ersatz `Ladenetz (DE*ESB)` usw. – betrifft 46 Kennungen, rund 12.300 Ladepunkte über `e_clearing_net`),
enercity (3 Schreibweisen). Ergebnis: 1.713 Betreiber statt 5.813 gemeldeter Namen. Die vielen kleinen
Betreiber (Hotels, Autohäuser, Firmenparkplätze) sind echt. Weitere Korrekturen bei Bedarf in der CSV ergänzen;
`dim_betreiber` zeigt je Name die Varianten (`namen_varianten`, `namen_beispiele`).

### 4.10 Zugangshinweis ✅ (Vorgabe 1.12.2026)
Spalte `zugang_hinweis` aus dem Standortnamen (`site_name`), Regel in `etl/gold_dbt/macros/zugang_hinweis.sql`:

| Wert | Standortname enthält (ohne Groß-/Kleinschreibung) |
|---|---|
| `privat / Mitarbeiter` | privat, nicht öffentlich, kein öffentliches, intern(e/er/es), Mitarbeiter, employee |
| `eingeschränkt (Kunden, Firma, Fuhrpark)` | Kundenparkplatz, nur für, only for, Hotelgäste, Anwohner, Fuhrpark, Firmenladen, Firmenzentrale – außer es steht „öffentlich“ dabei |
| leer | kein Hinweis (meist öffentlich) |

Nur ein Hinweis, keine Zusicherung: viele Betreiber nennen den Zugang nicht. Stand 1.12.2026: rund 2.750 Ladepunkte
`privat / Mitarbeiter` (davon Techem rund 1.900), rund 700 `eingeschränkt`. Alle Quellen eines realen Ladepunkts
liefern denselben Hinweis. Steht in `dim_ladepunkt` und allen fct_/agg_-Tabellen zum Filtern
(`WHERE zugang_hinweis IS NULL` = ohne erkennbar private Ladepunkte).

---

## 5. Entscheidungen

| # | Frage | Entscheidung |
|---|---|---|
| 1 | Was zählt als Ladevorgang? | ✅ zusammenhängende Folge `charging`/`occupied`, Unterbrechungen < 2 min überbrückt (4.4) |
| 2 | Verlauf der Stammdaten | ✅ nur Änderungen speichern (`gueltig_von`/`gueltig_bis`), siehe 4.2 |
| 3 | Sammelanbieter | ✅ bei Dubletten hat das Angebot des Betreibers Vorrang (`aggregator = true` in config.toml) |
| 4 | Sammler-Lücken | ✅ nur Lücken > 60 min machen Ladevorgänge unplausibel (4.5) |
| 5 | Erste Meldung / Abostart | ✅ Statuszeiten ab Abostart; Ladevorgänge mit echtem Beginn + Kennzeichen (4.4, 4.5) |
| 6 | Offener Vorgang | ✅ wird gespeichert (`laeuft`, `ende` leer), aber nicht gezählt |
| 7 | Bundesland | ✅ aus Koordinaten (4.8) |
| 8 | Preise | ✅ Preis zum Beginn, Blockiergebühr getrennt (4.7) |
| 9 | Wo rechnen | ✅ auf der VM im Parser-Dienst; je Lauf die letzten 3 Tage, ältere bleiben stehen |
| 10 | Ladepunkt-Kategorien | ✅ fünf Leistungsklassen in jeder Tabelle (4.6) |
| 11 | Betreiber | ✅ `quelle` (Mobilithek-Angebot) getrennt von `betreiber_id`/`betreiber_name` (tatsächlicher Betreiber), in jeder Tabelle; Tabelle `dim_betreiber` als Nachschlagewerk (4.9) |
| 12 | Tabellennamen 3_gold | ✅ Vorsatz nach Art: `dim_` Stammdaten, `fct_` Ereignisse, `agg_` Verdichtungen, `map_` Verknüpfungen (Abschnitt 6) |
| 13 | Preisverlauf | ✅ `fct_preis`: Abschnitt je echter Preisänderung und realem Ladepunkt; `agg_preis_monat` daraus (4.7) |
| 14 | Private Ladepunkte | ✅ `zugang_hinweis` aus dem Standortnamen, zum Filtern in jeder Tabelle (4.10) |
| 15 | `usage_type` | ✅ nicht in 3_gold (nur `electricVehicle` oder leer); bleibt in 2_silver |

---

## 6. 3_gold (Auswertungen)

Erzeugt vom dbt-Projekt `etl/gold_dbt` (seit 1.12.2026; je Tabelle eine SQL-Datei, Beschreibungen und Tests in
`models/gold/schema.yml` und `tests/`), gestartet von `etl/transform/build_gold_dbt.py` auf der VM nach jedem
Parser-Lauf (alle 15 min). Gebaut und getestet wird in einer eigenen DuckDB-Datei (`db/_dbt/gold.duckdb`); erst wenn
alle Tests bestehen, werden die Parquet-Dateien geschrieben (je Datei erst `.tmp`, dann umbenannt). Schlägt ein Test
fehl, bleibt 3_gold unverändert. Die dbt-Doku (Tabellen, Spalten, Abhängigkeiten) liegt als eine HTML-Datei in
`3_gold/_doku/gold_doku.html` (täglich bzw. nach Änderungen neu). Vorgänger `etl/transform/build_gold.py` (ohne
`fct_preis`, `zugang_hinweis`, mit `usage_type`) bleibt vorerst als Rückfallweg im Repo.
Tage = Kalendertage Europe/Berlin. „Stand“ = letzte Abrufzeit in den Silver-Daten. Statusmeldungen mit Zeitstempel nach
dem Stand (Uhr des Betreibers geht vor, z. B. Volkswagen ~1 s) zählen erst im nächsten Lauf.
`--rebuild` rechnet alles neu; sonst die letzten 3 Tage (fehlende Tage werden nachgeholt).
Alle Ladepunkt-Tabellen haben `quelle`, `betreiber_id`, `betreiber_name` (4.9) und `ladepunkt_kategorie`; die
Tabellen je Ladepunkt zusätzlich `master_id` und `ist_statusquelle`. Für Auswertungen ohne Dubletten:
`WHERE ist_statusquelle`. Alle Ladepunkt-Tabellen haben außerdem `zugang_hinweis` (4.10). Bis 30.11.2026 hieß `quelle` in 3_gold `betreiber` (Umstellung per `--rebuild`).

Tabellennamen (seit 30.11.2026): **`dim_`** = Stammdaten (wer/was/wo), **`fct_`** = Ereignisse (was passiert ist),
**`agg_`** = Verdichtungen (zusammengezählt), **`map_`** = Verknüpfungen. Frühere Namen: `abos`, `abruf_luecken`,
`ladepunkt_master`, `ladepunkt_zuordnung`, `betreiber`, `status_intervalle`, `ladevorgaenge`, `tag_ladepunkt`,
`monat_ladepunkt`, `bestand_monat`, `preis_monat`.
Achtung: `dim_ladepunkt` gibt es in beiden Schichten – in 2_silver mit Verlauf je Angebot, in 3_gold ein Eintrag
je realem Ladepunkt ohne Dubletten.

| Tabelle | Herkunft | Ablage | Inhalt |
|---|---|---|---|
| `dim_abo` | config.toml, Abrufprotokoll | `dim_abo.parquet` | Quelle, Abostart, Sammelanbieter ja/nein, dyn-Abo ja/nein |
| `fct_abruf_luecke` | Abrufprotokoll (dyn-Abos) | `fct_abruf_luecke.parquet` | Quelle, von, bis, Dauer (nur > 60 min) |
| `dim_ladepunkt` | **stat** (`status_quelle`: Angebot mit dyn-Abo, nicht ob Meldungen kommen) | `dim_ladepunkt.parquet` | ein Eintrag je realem Ladepunkt (`master_id` = EVSE-ID ohne `*`, sonst `quelle:point_id`): Stammdaten der Stammquelle, Betreiber mit `betreiber_id_herkunft` und `betreiber_name_quelle`, gemeldete `operator_id`/`operator_name`, Kreis, Bundesland, `geo_quelle`, Statusquelle (`status_quelle`, `status_point_id`), Anzahl/Liste der Quellen, `aktiv`, `erstmals`, `entfernt`, `zugang_hinweis` (4.10) |
| `map_ladepunkt_zuordnung` | **stat** | `map_ladepunkt_zuordnung.parquet` | jede (quelle, point_id) → `master_id`, Betreiber, `ist_stammquelle`, `ist_statusquelle` (Betreiber mit dyn-Daten vor Sammelanbieter) |
| `dim_betreiber` | **stat** | `dim_betreiber.parquet` | je `betreiber_name`: Herkunft des Namens, Ladepunkte (aktiv/gesamt), Betreiber-IDs, Quellen, Anzahl gemeldeter Namensvarianten und die 5 häufigsten |
| `fct_status_intervall` | **dyn** (`status_events`), Merkmale aus stat | `fct_status_intervall/datum=…/` | je Ladepunkt und Tag: Status, Kategorie, `seit` (echte Meldung), `von`/`bis` (an Mitternacht und Abostart geschnitten), `dauer_s`, `luecke_s`, `offen`, `letztes` |
| `fct_ladevorgang` | **dyn**, Merkmale aus stat, Preise dyn vor stat | `fct_ladevorgang/datum=…/` | Beginn, Ende, `dauer_min`, `laeuft`, `beginn_vor_abostart`, `charging_s`/`occupied_s`, `n_ueberbrueckt`, `plausibel`, `grund`, Preise zum Beginn (4.7); Datum = Tag des Beginns (frühestens Abostart) |
| `fct_preis` | **dyn + stat** (Silver `preise`, dyn vor stat) | `fct_preis.parquet` | je realem Ladepunkt ein Abschnitt je echter Preisänderung: `nr`, `gueltig_von`/`gueltig_bis`, `ist_aenderung`, Preisquelle (`quelle`, `point_id`, `preis_quelle` dyn/stat), kWh-, Minuten-, Blockier- und Grundpreis, `blockier_ab_min`, `tageszeitabhaengig` (12 Uhr), Betreiber, Kategorie, `zugang_hinweis` (4.7) |
| `agg_tag_ladepunkt` | **dyn**, Merkmale aus stat | `agg_tag_ladepunkt/datum=…/` | Anzahl (un)plausible Ladevorgänge, mittlere/mediane Dauer, Ladezeit h, `auslastung_pct` (belegt / (frei + belegt)), `ladend_pct`, Ausfall- und unbekannt-Stunden, `abdeckung_pct`, Sekunden je Kategorie, `tag_abgeschlossen` |
| `agg_monat_ladepunkt` | **dyn**, Merkmale aus stat | `agg_monat_ladepunkt/monat=…/` | wie Tag, je Monat summiert; Dauer-Mittel/Median aus den Ladevorgängen des Monats |
| `agg_bestand_monat` | **stat** | `agg_bestand_monat.parquet` | je Monat (Stichtag Monatsende bzw. Stand), Quelle, Betreiber (ID + Name), Bundesland, Kategorie: Ladepunkte, AC, DC, Leistung kW, Typ 2 / CCS / CHAdeMO / Schuko, Zu- und Abgänge (erster Monat einer Quelle = Ausgangsbestand, ohne Zugänge), je `zugang_hinweis` |
| `agg_preis_monat` | **dyn + stat** (aus `fct_preis`) | `agg_preis_monat.parquet` | je Monat, Quelle, Betreiber (ID + Name), Kategorie: Ladepunkte, mit Preis, kWh-Preis Median/Min/Max, Anteil und Median Minutenpreis, Anteil/Median/ab-Minute Blockiergebühr, Grundpreis, Anteil tageszeitabhängig, Preisänderungen, Änderung kWh-Median zum Vormonat; aus `fct_preis`, je `zugang_hinweis`, Preisänderungen je realem Ladepunkt (4.7) |

Zwischenstände (nicht im Abgleich zum Laptop): `db/_dbt/` – Arbeits-DB `gold.duckdb` (alle Modelle, auch die
tagesweisen Tabellen über alle Tage), Dateiindex `status_dateien.parquet`, `dbt_target/` (Manifest, Logs).

Beispiel (DuckDB):
```sql
SELECT ladepunkt_kategorie, count(*) vorgaenge, median(dauer_min) median_min
FROM 'db/3_gold/fct_ladevorgang/*/*.parquet' WHERE plausibel AND ist_statusquelle GROUP BY 1;

SELECT betreiber_name, sum(ladepunkte) ladepunkte
FROM 'db/3_gold/agg_bestand_monat.parquet' WHERE monat = '2026-11' GROUP BY 1 ORDER BY 2 DESC LIMIT 20;
```
