# Datenmodell – Mobilithek AFIR-Ladedaten

**Status: v2 freigegeben** · 29.11.2026, 15:45 Uhr · 3_gold ergänzt 30.11.2026 · Betreiber (4.9) ergänzt 30.11.2026 abends · Preisverlauf `fct_preis`, Zugangshinweis (4.7, 4.10) 1.12.2026 · Spalten aller Gold-Tabellen (6.1–6.12) 2.12.2026 · `agg_stunde` (6.14) 6.12.2026

Grundlage: Bestandsaufnahme aller bisher gelieferten Rohdaten
- statisch: 43 Betreiber, Vollbestände mit zusammen 74.076 Standorten, 94.864 Säulen, 202.336 Ladepunkten
- dynamisch: 38 Betreiber, 7.354 Pakete, rund 528.000 Statusmeldungen (ca. 1 Stunde)
- noch ohne Daten: evry (dyn/stat), k_u_l_rudnick_stat, parklade (HTTP 404), 17 beantragte Abos

Legende: ✅ in echten Daten belegt (Zahl = Angebote, die das Feld füllen / Angebote mit Daten dieser Art; Abschnitt 3: Stand 11.12.2026, 44 Angebote mit Stammdaten, 39 mit dyn-Daten; täglich neu berechnet von `scripts/abdeckung_schema.py`) · ⚠️ Annahme · ❓ Entscheidung offen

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
    std["agg_stunde"]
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
  ilp --> si & lv & tag & std & glp & map & betr & fp & pm & best
  ipr --> lv & fp
  imon --> pm & best
  lue --> si
  si --> lv & tag & std & glp
  lv --> tag & mon
  tag --> mon
  fp --> pm
  classDef neben stroke-dasharray: 5 4
  class cfg,ref,iabo,ilp,imon,ipr neben
```

Kurz: **Bestand und Stammdaten** in Gold kommen aus stat, **Status, Ladevorgänge und Auslastung** aus dyn (mit
Merkmalen aus stat), **Preise** aus beiden (dyn vor stat). Fast alles läuft über den realen Ladepunkt (`int_master`,
`master_id`); nur `fct_status_intervall` (Silver `status_events`) und `fct_abruf_luecke` (Abrufprotokoll) lesen ihre
Quelle direkt. `dim_ladepunkt` nimmt zusätzlich den aktuellen Status aus `fct_status_intervall` und wird deshalb als
letztes gebaut. Herkunft je Gold-Tabelle: Abschnitt 6.

## 2. Befunde, die das Schema bestimmen

| # | Befund | Folge für das Schema |
|---|---|---|
| 1 | Hülle uneinheitlich: stat immer `payload`; dyn meist `messageContainer.payload[]`, bei manchen direkt `payload` ✅ | Parser sucht die Publikation generisch |
| 2 | Dyn-Meldungen verweisen nur per UUID auf Ladepunkte; **alle** dyn-UUIDs finden sich in den Stammdaten **desselben** Betreibers ✅ 38/38 | Join `status_events` → `dim_ladepunkt` über (`betreiber`, `point_id`) |
| 3 | Dyn = Änderungen (deltaPull) plus regelmäßige Gesamtstände (snapshotPull), stat = Vollbestand ✅ | Stat: jedes Paket ist ein Schnappschuss; dyn: Anfangsstatus je Ladepunkt unbekannt bis zur ersten Meldung; Gesamtstände siehe 4.11 |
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
| publication_time | TIMESTAMPTZ | publicationTime | ✅ 39/39 |
| operator_bna | VARCHAR | publicationCreator.nationalIdentifier | ✅ 39/39 |
| site_id, station_id | VARCHAR | …SiteStatus/StationStatus.reference.idG | ✅ 39/39 |
| point_id | VARCHAR | reference.idG | ✅ 39/39 |
| status | VARCHAR | status.value (Originalwert) | ✅ 39/39 |
| status_kategorie | VARCHAR | abgeleitet, siehe 4.1 | |
| operation_status | VARCHAR | operationStatus.value | ✅ 20/39 |
| opening_status | VARCHAR | openingStatus.value | ✅ 18/39 |
| last_updated | TIMESTAMPTZ | lastUpdated (Zeitpunkt der Änderung) | ✅ 36/38 im Rohfeed (29.11.) – fehlt er, gilt publication_time (in Silver daher immer gefüllt) |
| current_power_kw | DOUBLE | currentChargingPower / 1000 | ✅ 4/39 |
| remaining_min | DOUBLE | remainingChargingTime | ✅ 2/39 |
| status_text | VARCHAR | statusDescription | ✅ 2/39 |
| aus_gesamtstand | BOOLEAN | abgeleitet: Zeile stammt aus einem vollständigen Gesamtstand (Korrektur oder `nicht_gemeldet`, 4.11); leer bei Zeilen vor dem 4.12.2026 | |

### 3.2 `preise` (dyn und stat) – eine Zeile je Preisbestandteil
Duplikatschlüssel: (`betreiber`, `point_id`, `rate_id`, `rate_last_updated`, `price_type`, `from_minute`)

| Spalte | Typ | Quelle (energyRate / energyRateUpdate …) | |
|---|---|---|---|
| quelle | VARCHAR | `stat` oder `dyn` | |
| point_id | VARCHAR | Ladepunkt (bei Säulen-Tarif: jeder Ladepunkt der Säule) | ✅ stat 40/44 · dyn 14/39 |
| rate_id | VARCHAR | idG / energyRateReference.idG | ✅ stat 40/44 · dyn 14/39 |
| rate_last_updated | TIMESTAMPTZ | lastUpdated | ✅ stat 40/44 · dyn 14/39 |
| rate_name | VARCHAR | rateName | ✅ stat 10/44 · dyn 0/39 |
| rate_policy | VARCHAR | ratePolicy (z. B. adHoc) | ✅ stat 40/44 · dyn 0/39 |
| currency | VARCHAR | applicableCurrency | ✅ stat 40/44 · dyn 0/39 |
| price_type | VARCHAR | priceType: pricePerKWh · pricePerMinute · basePrice · flatRate · other | ✅ stat 40/44 · dyn 14/39 |
| value | DECIMAL(10,4) | value | ✅ stat 40/44 · dyn 14/39 |
| tax_included | BOOLEAN | taxIncluded | ✅ stat 38/44 · dyn 14/39 |
| tax_rate | DECIMAL(5,2) | taxRate | ✅ stat 35/44 · dyn 12/39 |
| from_minute, to_minute | INTEGER | timeBasedApplicability (z. B. Minutenpreis ab Minute 240) | ✅ stat 26 / 6 von 44 · dyn 8 / 3 von 39 |
| price_cap | DECIMAL(10,4) | priceCap | ✅ stat 16/44 · dyn 4/39 |
| valid_from, valid_to | TIMESTAMPTZ | overallPeriod.overallStartTime/EndTime | ✅ stat 23 / 8 von 44 · dyn 3 / 1 von 39 |
| time_from, time_to | TIME | recurringTimePeriodOfDay | ✅ stat 19/44 · dyn 1/39 |
| days | VARCHAR | applicableDay, kommagetrennt | ✅ stat 3/44 · dyn 1/39 |
| payment_means | VARCHAR | payment.paymentMeans, kommagetrennt | ✅ stat 26/44 · dyn 0/39 |
| price_note | VARCHAR | additionalInformation | ✅ stat 16/44 · dyn 2/39 |

### 3.3 `dim_standort` (stat) – eine Zeile je Standort und Änderung
Schlüssel: (`betreiber`, `site_id`, `gueltig_von`)

| Spalte | Typ | Quelle (energyInfrastructureSite …) | |
|---|---|---|---|
| gueltig_von, gueltig_bis | TIMESTAMPTZ | publicationTime des Pakets, in dem die Fassung erstmals vorkam / in dem sie geändert wurde oder verschwand (NULL = aktuell) | |
| site_id | VARCHAR | idG | ✅ 44/44 |
| site_name | VARCHAR | name | ✅ 40/44 |
| site_type | VARCHAR | typeOfSite | ✅ 27/44 |
| brand | VARCHAR | brand | ✅ 15/44 |
| operator_id | VARCHAR | operator.externalIdentifier (z. B. DE\*EWE) | ✅ 27/44 |
| operator_name | VARCHAR | operator.name / legalName | ✅ 34/44 |
| owner_name | VARCHAR | owner.name | ✅ 23/44 |
| lat, lon | DOUBLE | coordinatesForDisplay oder pointByCoordinates | ✅ 36/44 |
| street | VARCHAR | addressLine (Straße + Hausnummer) | ✅ 33/44 |
| postcode, city, country | VARCHAR | address | ✅ 33/44 |
| nuts | VARCHAR | nutsArea.nutsCode | ✅ 6/44 (+17/44 auf Säulenebene) |
| opening_hours | VARCHAR | operatingHours: `24/7` oder Kurzform | ✅ 29/44 |
| accessibility | VARCHAR | accessibility | ✅ 7/44 |
| last_updated | TIMESTAMPTZ | lastUpdated | ✅ 12/44 |

### 3.4 `dim_station` (stat) – eine Zeile je Ladesäule und Änderung
Schlüssel: (`betreiber`, `station_id`, `gueltig_von`)

| Spalte | Typ | Quelle (energyInfrastructureStation …) | |
|---|---|---|---|
| gueltig_von, gueltig_bis, site_id, station_id | | wie oben | ✅ 44/44 |
| bnetza_id | VARCHAR | externalIdentifier (stationIdBNetzA) | ✅ 7/44 |
| total_max_kw | DOUBLE | totalMaximumPower / 1000 | ✅ 43/44 |
| number_of_points | INTEGER | numberOfRefillPoints | ✅ 44/44 |
| auth_methods | VARCHAR | authenticationAndIdentificationMethods | ✅ 34/44 |
| parking_spaces | INTEGER | dedicatedParkingSpaces.numberOfSpaces | ✅ 28/44 |
| roofed, illuminated | BOOLEAN | amenities | ✅ 24/44 |
| vehicle_categories | VARCHAR | applicableForVehicles (z. B. m1, n1) | ✅ 27/44 |
| lat, lon, street, postcode, city, nuts | | wie Standort, falls bei der Säule angegeben | ✅ 17–21/44 |

### 3.5 `dim_ladepunkt` (stat) – eine Zeile je Ladepunkt und Änderung
Schlüssel: (`betreiber`, `point_id`, `gueltig_von`)

| Spalte | Typ | Quelle (refillPoint …) | |
|---|---|---|---|
| gueltig_von, gueltig_bis, site_id, station_id, point_id | | | ✅ 44/44 |
| evse_id | VARCHAR | externalIdentifier (evseId) | ✅ 37/44 |
| current_type | VARCHAR | ac / dc | ✅ 44/44 |
| max_power_kw | DOUBLE | max(connector.maxPowerAtSocket) / 1000 | ✅ 43/44 |
| connectors | VARCHAR | connectorType, kommagetrennt | ✅ 44/44 |
| number_of_connectors | INTEGER | numberOfConnectors | ✅ 44/44 |
| voltage, max_current | DOUBLE | connector.voltage / maximumCurrent | ✅ 31/44 |
| charging_mode | VARCHAR | chargingMode | ✅ 21/44 |
| usage_type | VARCHAR | usageType | ✅ 26/44 |
| green_energy | BOOLEAN | electricEnergy.isGreenEnergy | ✅ 26/44 |
| smart_charging | VARCHAR | smartRechargingServices | ✅ 11/44 |
| last_updated | TIMESTAMPTZ | lastUpdated | ✅ 13/44 |

### 3.6 `abrufe` – Abrufprotokoll (aus polls.csv), unverändert ✅

### 3.7 `gesamtstaende` (dyn) – eine Zeile je Gesamtstand-Paket (ab 4.12.2026)
Geschrieben für jedes Paket, das als Gesamtstand gekennzeichnet ist (`snapshotPull`/`snapshotPush`) oder keinen
`messageContainer` hat. Grundlage für die Feed-Qualität in `dim_abo` (4.11).

| Spalte | Typ | Bedeutung |
|---|---|---|
| publication_time | TIMESTAMPTZ | publicationTime |
| container | BOOLEAN | Paket hat einen `messageContainer` |
| protokoll | VARCHAR | messageContainer.exchangeInformation.exchangeContext.codedExchangeProtocol |
| n_lp | INTEGER | Ladepunkte im Paket |
| n_bekannt | INTEGER | bis dahin gemeldete Ladepunkte des Angebots (ohne `nicht_gemeldet`) |
| vollstaendig | BOOLEAN | Gesamtstand mit mindestens 80 % von `n_bekannt` |
| n_korrektur | INTEGER | Ladepunkte, deren Status erst dieser Gesamtstand geändert hat |
| n_nicht_gemeldet | INTEGER | Ladepunkte, die darin fehlten und `nicht_gemeldet` erhielten |

---

## 4. Regeln

### 4.1 Status → Kategorie
| Kategorie | Werte (Anzahl Meldungen in 1 h) | |
|---|---|---|
| **frei** | available (314.713) | ✅ |
| **belegt** | charging (140.094), occupied (27.265), blocked (14.870), reserved (26) | ✅ entschieden |
| **außer Betrieb** | inoperative (6.792), unavailable (5.313), outOfOrder (5.222), faulted (1.356) | ✅ |
| **unbekannt** | unknown (11.020), removed (1.601), planned (12); `nicht_gemeldet` (vom Parser, 4.11) | ✅ |

### 4.2 Stammdaten-Verlauf: nur Änderungen speichern ✅
Die Tabellen `dim_standort`, `dim_station`, `dim_ladepunkt` speichern je Objekt eine Zeile pro **Änderung**
mit `gueltig_von` / `gueltig_bis` (statt `stand`). Neue Zeile nur, wenn sich ein fachliches Feld ändert
(`last_updated`, `fetched_utc`, `source_file` zählen nicht). `gueltig_bis` = NULL → aktuell gültig.
Verschwindet ein Objekt aus dem Vollbestand, wird `gueltig_bis` gesetzt (= abgebaut/entfernt).
Ansichten `*_aktuell` zeigen den neuesten Stand; Abfrage „Stand am Tag X“ über `gueltig_von <= X < gueltig_bis`.
Umfang: ca. 200.000 Zeilen einmalig, danach nur Änderungen. Rohdaten bleiben in 1_bronze vollständig erhalten.

### 4.3 Dubletten (`dim_ladepunkt` in 3_gold)
✅ entschieden. Viele Ladepunkte werden von mehreren Angeboten gemeldet: vom Betreiber selbst und zusätzlich von
Sammelanbietern (Eco-Movement, eRound, chargecloud, vaylens, e-clearing.net, Road Public Network; Kennzeichnung
`aggregator = true` in `config.toml`). 3_gold führt sie zu einem **realen Ladepunkt** (`master_id`) zusammen.

**Schlüssel `master_id`** (`int_lp_basis`, `int_zuordnung`):
- mit EVSE-ID: EVSE-ID ohne Sonderzeichen in Großbuchstaben, z. B. `DE*WLN*E123` → `DEWLNE123`
- ohne EVSE-ID im EVSE-Feld: `quelle:point_id`, z. B. `tesla:DETSLE12345` – dieser Ladepunkt bleibt eigenständig,
  auch wenn ein anderes Angebot ihn mit EVSE-ID meldet

Das entspricht dem offiziellen Format (ISO 15118-2 Anhang H, DIN SPEC 91286):
`Land (2) * Betreiber-ID (3) * E Ladepunkt-Nummer (1–30)`. Das `*` ist optional, Groß-/Kleinschreibung zählt nicht –
genau diese beiden Varianten gleicht die Normalisierung aus (e_clearing_net, VW, Qwello und smatrics liefern ohne `*`).
Weitere Angleichungen sind nicht formatkonform: `DE*WAG*EE1069` (Nummer `E1069`) ist formal eine andere ID als
`DE*WAG*E1069` (Nummer `1069`).

**Welches Angebot gilt** (je `master_id` genau eine Stammquelle, höchstens eine Statusquelle; Spalten
`ist_stammquelle` / `ist_statusquelle` in `map_ladepunkt_zuordnung`):

| Rolle | Reihenfolge | wofür |
|---|---|---|
| Stammquelle | gemeldet vor entfernt → Betreiber vor Sammelanbieter → mit dyn-Abo vor ohne → alphabetisch | Stammdaten in `dim_ladepunkt` (Leistung, Ort, Betreiber), Preise |
| Statusquelle | nur Angebote mit dyn-Abo: gemeldet vor entfernt → Betreiber vor Sammelanbieter → alphabetisch | Status, Ladevorgänge, Auslastung; Auswertung ohne Dubletten mit `WHERE ist_statusquelle` |

Die Tabellen `fct_` und `agg_` enthalten weiter alle Angebotszeilen (auch die doppelten Statusmeldungen der
Sammelanbieter); erst `ist_statusquelle` filtert auf einen Datensatz je realem Ladepunkt.

Stand 3.12.2026: 198.231 Angebotszeilen → 195.429 reale Ladepunkte; 2.802 aktive davon werden von mehreren Angeboten
gemeldet. Doppelte `master_id` gibt es nicht (dbt-Test `unique`).

**Grenzen – Dubletten, die die Regel nicht erkennt** (derselbe physische Ladepunkt mit verschiedenen `master_id`):
- keine EVSE-ID im EVSE-Feld, obwohl die `point_id` eine ist: bei monta 171 Ladepunkte, die ein anderes Angebot
  mit EVSE-ID meldet (chargecloud, EnBW, Tesla, EDRI, evry, enio: keine Überschneidung)
- Sammelanbieter schreiben die EVSE-ID um, z. B. Eco-Movement `DE*WAG*EE1069` / virta `DE*WAG*E1069`,
  Eco-Movement `DE*MER*E003623*01` / lichtblick `DE*BDO*E003623*01`, eRound `DE*2GO*E0155*1` / EWE `DE*EWE*E000155S01*01`
- Schätzung über gleichen Ort (~10–100 m) mit gleicher Leistung und gleichen Steckern: rund **600–1.200 Ladepunkte
  (0,3–0,6 %)**, fast immer mit Eco-Movement beteiligt. Für Gesamtzahlen vernachlässigbar, bei einzelnen Betreibern
  (Westfalen AG, EWE Go) spürbar. Keine harte Obergrenze: echte Nachbarn am selben Ort zählen mit, Dubletten mit stark
  abweichenden Koordinaten fehlen.
- 318 EVSE-IDs bei Eco-Movement verletzen das Format (z. B. Punkt in `DE*SOK*E40612402.00131*1`); sie werden trotzdem
  normalisiert verwendet.

### 4.4 Ladevorgang ✅ (geändert 30.11.2026)
Die Feeds melden keine Ladevorgänge, sondern nur Statuswechsel je Ladepunkt. Typischer Ablauf:

```
10:00 available
10:03 occupied     ← Stecker drin, Auto noch nicht autorisiert
10:04 charging     ← lädt
10:52 occupied     ← Ladung fertig, Auto steht noch
10:58 available    ← weggefahren
```

Jeden Abschnitt mit `charging` oder `occupied` einzeln zu zählen, ergäbe hier drei Vorgänge statt einem; `occupied`
ist meist nur ein Zwischenstatus (2/3 kürzer als 2 min). Deshalb:

1. **Ein Ladevorgang ist eine zusammenhängende Folge** von Abschnitten mit `charging` oder `occupied` – im Beispiel
   ein Vorgang von 10:03 bis 10:58 (55 min). Beginn und Ende kommen aus `last_updated` (Zeitpunkt der Änderung laut
   Betreiber), nicht aus dem Abrufzeitpunkt. `charging_s` / `occupied_s` zeigen, wie viel davon geladen bzw. nur
   gestanden wurde.
2. **Unterbrechungen unter 2 min** mit beliebigem anderem Status (z. B. kurz `available` oder `unknown` beim
   Neuverbinden der Säule) werden überbrückt; der Vorgang läuft weiter. Zähler: `n_ueberbrueckt`.
3. **`blocked` / `reserved`** zählen als belegt (Auslastung), erzeugen aber keinen Ladevorgang.
4. **Plausibilität:** Jeder Vorgang wird gespeichert, gezählt werden nur plausible (`plausibel`). Sonst steht in `grund`:

   | `grund` | Bedeutung |
   |---|---|
   | `zu_kurz` | unter 2 min (Stecker rein und gleich wieder raus, Fehlmeldung) |
   | `luecke` | Abruflücke > 60 min im Vorgang; Beginn oder Ende nicht sicher bekannt (4.5) |
   | `laeuft` | noch nicht beendet (`ende` leer) |

   Eine Höchstdauer gibt es nicht: Lange Meldungen werden so gezählt, wie der Betreiber sie liefert. Gelesen werden
   die Statusabschnitte nur bis 2 Tage nach dem Beginn; längere Vorgänge können deshalb eine zu kurze Dauer haben
   oder `laeuft` bleiben.

5. **Beginn vor dem Abostart:** Beim ersten Abruf laden bereits Autos. Der echte Beginn aus `last_updated` bleibt
   erhalten, damit die Dauer stimmt (Kennzeichen `beginn_vor_abostart`); gezählt wird der Vorgang am Tag des
   Abostarts (`datum`).

Geändert am 30.11.2026: vorher war jeder einzelne `charging`- oder `occupied`-Abschnitt ein eigener Ladevorgang
(zu viele Vorgänge, zu kurze Dauern).

Grenzen der Regel:
- `dauer_min` ist eher die **Belegungsdauer**: Stehen nach dem Laden zählt mit, solange `occupied` gemeldet wird.
  Reine Ladezeit: `charging_s`.
- Betreiber, die nur `charging` und nie `occupied` melden, haben dadurch kürzere Dauern als andere.
- Pausiert ein Auto die Ladung 2 min oder länger, entstehen zwei Vorgänge.
- Offen: Qwello mit auffällig kurzem Median (~5 min).

### 4.5 Abostart, Abruflücken, Datenabdeckung ✅
- **Abostart** je Betreiber = erster Abruf mit Daten (HTTP 200) seines dyn-Abos (`polls*.csv`). Einmal
  festgestellt, bleibt er in `3_gold/dim_abo.parquet` (auch wenn `polls.csv` später rotiert wird). Bezugspunkt ist
  das jeweilige Abo, kein festes Datum (wichtig für später freigeschaltete Abos).
- Die erste Meldung je Ladepunkt ist ein Anfangszustand („Status X seit …“), kein Verlauf. Statuszeiten
  (Auslastung) zählen erst **ab Abostart**.
- **Abruflücke** = mehr als 60 min ohne erfolgreichen Abruf (HTTP 200/204/304) eines dyn-Abos. Kürzere Lücken
  kosten keine Daten: Die Mobilithek liefert je Abo ein Paket nach dem anderen ab dem zuletzt abgeholten
  (ETag); was nicht abgeholt oder abgebrochen wurde, kommt beim nächsten Abruf (geprüft an der Lücke
  29.11. 13:53–13:56 und an Zeitüberschreitungen am 11.12.).
- **Grenze:** Veröffentlicht ein Betreiber schneller, als abgeholt wird, wächst der Rückstand über Stunden,
  bis der Abruf auf „jetzt“ springt; die Pakete dazwischen fehlen endgültig. Vermutlich hält die Mobilithek
  je Abo nur einen begrenzten Vorrat (nicht nachgewiesen). `fct_abruf_luecke` erkennt das nicht, weil jeder
  Abruf gelingt. Betroffen bis 11.12.2026 abends: Tesla, EnBW, Wirelane (Rückstand 8–20 h, Teile fehlen).
  Seitdem ruft der Sammler solche Abos ohne Minutentakt ab (Dauerabruf, #42); Tesla holt auch so nicht
  vollständig auf.
- **Datenabdeckung** = erfasste Zeit ohne Abruflücken / Länge des Tages (am laufenden Tag: bis zum Stand).
- Verspätete Pakete (EnBW, Tesla, Wirelane bis 11.12.2026 im Median 8–14 h) lagen nicht an den Betreibern:
  `publicationTime` war beim Abruf schon Stunden alt, der Rückstand entstand beim Abholen (#42) →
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
- Getrennt ausgewiesen: `kwh_preis`, `minuten_preis` (ab Ladebeginn), `blockier_preis` + `blockier_ab_min` +
  `blockier_bezug` (Blockiergebühr, siehe unten), `grundpreis` (basePrice/flatRate), `tageszeitabhaengig`.
- Preisänderung = anderer Inhalt (Art, Betrag, ab Minute, Tageszeit). Ein verschobenes `valid_from` allein zählt
  nicht (chargecloud veröffentlicht täglich neu, ohne den Preis zu ändern).

**Preisverlauf `fct_preis`** (ab 1.12.2026): je realem Ladepunkt Abschnitte `gueltig_von`–`gueltig_bis`
(leer = gilt noch), durchnummeriert mit `nr`.
- Preisquelle: die Stammquelle, wenn sie Preise liefert, sonst die Statusquelle (Spalte `quelle`).
- Werte wie oben (dyn vor stat, günstigste passende Zeile), Tageszeit 12 Uhr Ortszeit.
- Geprüft wird an jedem Zeitpunkt, an dem sich der Preis ändern kann: neuer Preisstand (dyn oder stat), Beginn oder
  Ende der Gültigkeit einer Preiszeile (`valid_from`/`valid_to`). Ein neuer Abschnitt beginnt nur, wenn sich
  kWh-, Minuten-, Blockier- oder Grundpreis, Blockier-Beginn oder -Bezug oder `tageszeitabhaengig` ändern.
- `ist_aenderung` = echte Preisänderung: nicht der erste Abschnitt und Herkunft (dyn/stat) wie davor. Der einmalige
  Wechsel von stat zu dyn beim ersten dyn-Preis beginnt einen Abschnitt, zählt aber nicht – die Werte weichen dort oft
  nur in der Darstellung ab.
- Vor dem ersten Abschnitt gilt der erste.
- `agg_preis_monat` nimmt je Ladepunkt den Abschnitt, der zum Stichtag galt; `preisaenderungen` = Abschnitte mit
  `ist_aenderung`, die im Monat beginnen, je realem Ladepunkt einmal (bis 1.12.2026: je Angebotszeile, also mit
  Dubletten bei Sammelanbietern – rund doppelt so viele).
- Beispiel echter Änderungen: edri setzt die Blockiergebühr im dyn-Feed abends auf 0 und morgens wieder auf 0,10 €.

**Blockiergebühr** ✅ (4.12.2026). Das AFIR-Profil hat dafür kein eigenes Feld. Empfohlen ist ein zusätzlicher
Minutenpreis mit Hinweistext, z. B. „Blockadegebühr ab 15 Minuten ohne Laden“ (Profil-Repo MobilithekDE, Issue #16).
Die Anbieter machen es unterschiedlich, deshalb wertet `int_preis_zeile` auch `price_note` aus (Silver bleibt wie geliefert):

| Fall | Beispiel (Hinweistext) | Auslegung |
|---|---|---|
| `from_minute` > 0 | – | Blockiergebühr ab Minute X nach Ladebeginn |
| Minute nur im Text | vaylens dyn: „Der Minutenpreis wird erst nach 240 Minuten erhoben“ | Minute aus dem Text (`nach N min`, `ab N min`), sonst wie oben |
| ab Ladeende | eulektro, inselwerke u. a.: „ab 120min nach Ladeende, nicht ab Ladebeginn“ | `blockier_bezug` = `Ladeende`, auch ab Minute 0 |
| ohne Laden | lichtblick: „Parkgebühr je Minute, in der das Fahrzeug nicht lädt“ | `blockier_bezug` = `ohne Laden`, auch ab Minute 0 |

Blockiergebühr = Minutenpreis > 0 mit Minute > 0 oder Bezug `Ladeende`/`ohne Laden`. `minuten_preis` ist nur noch
ein Minutenpreis ab Ladebeginn ohne solchen Bezug. `blockier_bezug` gehört zum günstigsten Blockierpreis, in
`agg_preis_monat` der häufigste Bezug der Gruppe. Wirkung beim Umstellen: vaylens rund 3.000 Ladepunkte vom
Minutenpreis zur Blockiergebühr (vorher keine einzige, weil der dyn-Preis die Minute nur im Text nennt), lichtblick
rund 500, inselwerke 26. Neue Formulierungen anderer Anbieter erkennt die Regel nicht automatisch.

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


### 4.11 Gesamtstände (Snapshots) ✅ (4.12.2026)
Laut AFIR-Profil (Kapitel 2.2, Rev2) sendet jedes dyn-Angebot neben den Änderungen (Delta) spätestens nach 3.500
Änderungsmeldungen oder 6 Stunden einen Gesamtstand aller Ladepunkte. Die Mobilithek liefert ihn beim Abholen als
`codedExchangeProtocol` = `snapshotPull` (bzw. `snapshotPush`).

- **Vollständig** ist ein Gesamtstand mit mindestens 80 % der bis dahin gemeldeten Ladepunkte des Angebots. Manche
  Angebote kennzeichnen auch Teilmeldungen als Gesamtstand (volkswagengroupcharging: 1 Ladepunkt je Paket,
  road_public_network, elu_mobility); diese gelten als Deltas.
- Zeilen aus einem vollständigen Gesamtstand tragen `aus_gesamtstand = true`. Weicht der Status von unserem Stand ab,
  fehlte vorher eine Änderungsmeldung (**Korrektur**).
- Ladepunkte, die in einem vollständigen Gesamtstand **fehlen**, erhalten eine Zeile mit Status `nicht_gemeldet`
  (Kategorie unbekannt) zur Abrufzeit. Damit enden ihr letzter Status und offene Ladevorgänge, statt für immer
  weiterzulaufen. Taucht der Ladepunkt wieder auf, gilt seine Meldung ab dem Abruf, falls ihr Zeitstempel älter ist.
- Gilt ab 4.12.2026 (Silver vorher ohne Gesamtstand-Kennzeichen; Neuaufbau nur aus den Tagesarchiven).
- Feed-Qualität je Angebot in `dim_abo` (letzte 7 Tage): Gesamtstände je Tag, größter Abstand, Teil-Gesamtstände,
  Korrekturen, nicht mehr gemeldete Ladepunkte, Pakete ohne `messageContainer`; Bewertung `ok` (höchstens 6,5 h
  Abstand: 6 h Vorgabe plus 30 min Spielraum), `zu selten`, `keine`, `falsch gekennzeichnet`, `ohne messageContainer`.

Stand 4.12.2026 (Rohpakete 0–16 Uhr UTC): Gesamtstand höchstens alle 6 h bei monta, lichtblick, virta, eround,
vaylens, ewe; nur einmal täglich bei eco_movement, chargecloud, enbw, tesla, e_clearing_net, wirelane u. a.; alle
1–5 min bei edri, evry, grid, qwello; keiner bei 13 kleinen Angeboten; gp_joule ohne `messageContainer`. Vollständige
Gesamtstände zeigten z. B. 490 nicht mehr gemeldete Ladepunkte bei eround (115 davon zuletzt belegt), 451 bei
eco_movement. Tesla meldet im täglichen Gesamtstand (08:00 UTC) rund drei Viertel der Ladepunkte als `unknown`.

### 4.12 Wirksame Ladeleistung ✅ (6.12.2026)
Die Säule (`dim_station.total_max_kw`, AFIR `totalMaximumPower`) meldet, wie viel Leistung alle Ladepunkte zusammen
abgeben können. Teilen sich Ladepunkte die Leistung (z. B. zwei 300-kW-Punkte an einer 300-kW-Säule), ist die Summe
der Nennleistungen zu hoch. `dim_ladepunkt.max_power_kw_wirksam` begrenzt deshalb die Nennleistung anteilig:

- Gesamtleistung der Säule zählt nur, wenn sie **> 0**, **kleiner als die Summe** der Nennleistungen der gemeldeten
  Ladepunkte der Säule (mit Leistungsangabe) und **mindestens so groß wie der größte einzelne Ladepunkt** ist. Sonst
  fehlt sie (volkswagengroupcharging), ist nur aufaddiert (die meisten Sammelanbieter) oder hat einen Einheitenfehler
  (eround, enio: Faktor ~1000 zu klein) und wird ignoriert, nicht hochgerechnet.
- `max_power_kw_wirksam = max_power_kw × Gesamtleistung / Summe der Ladepunkte`, sonst `max_power_kw`; leer ohne
  Leistungsangabe. Gerechnet je Angebot und Säule der Stammquelle, jüngste Fassung (keine Historie wie bei allen
  Stammdaten).
- Ladepunkt-Kategorie (4.6) und Ladepunktart im Dashboard richten sich weiter nach der **Nennleistung**
  `max_power_kw`. Das Dashboard nutzt `max_power_kw_wirksam` nicht (Entscheidung 6.12.2026 abends: überall
  Nennleistung, dazu die stationsbasierte Ladeleistung als eigene Kachel); die Spalte bleibt für Auswertungen.

Stand 6.12.2026 (gemeldete Ladepunkte): 26.190 Ladepunkte an 10.016 Säulen begrenzt, v. a. enbwmobility (11.737 LP,
−1.086 MW), tesla (4.025 LP, −935 MW: 250 kW je Säule mit 8–20 Ladepunkten à 250 kW; Regel bewusst ohne Ausnahme),
ewe (−273 MW), monta (−169 MW), eco_movement (−130 MW). Ladeleistung gesamt 14.989 → 12.313 MW (−17,9 %), HPC
11.625 → 9.092 MW (−21,8 %), SLP 1.359 → 1.269 MW, NLP 2.006 → 1.952 MW.

**Stationsbasiert, ohne Plausibilitätsprüfung** (`dim_ladepunkt.max_power_kw_station`, eigener KPI
`Ladeleistung stationsbasiert` in Dashboard A seit 6.12.2026, immer für alle Ladepunkte – der Filter Ladepunktart
wirkt darauf nicht; KPI `Ladeleistung`, Ring, Karte und Top 10 rechnen mit der Nennleistung): `max_power_kw × Gesamtleistung / Summe der Ladepunkte`, sobald die Säule eine
Gesamtleistung > 0 meldet, sonst `max_power_kw`; Summe je Säule = gemeldete Gesamtleistung. Einheitenfehler und
aufaddierte Werte gehen so ein, wie gemeldet. Stand 6.12.2026: gesamt 10.666 MW (HPC 7.719, SLP 1.221, NLP 1.726),
v. a. eround 1.446 → 257 MW (Einheitenfehler), vaylens 422 → 312 MW, eco_movement 6.184 → 5.831 MW gegenüber wirksam.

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
| 8 | Preise | ✅ Preis zum Beginn, Blockiergebühr getrennt, auch aus dem Hinweistext (4.7) |
| 9 | Wo rechnen | ✅ auf der VM im Parser-Dienst; je Lauf die letzten 3 Tage, ältere bleiben stehen |
| 10 | Ladepunkt-Kategorien | ✅ fünf Leistungsklassen in jeder Tabelle (4.6) |
| 11 | Betreiber | ✅ `quelle` (Mobilithek-Angebot) getrennt von `betreiber_id`/`betreiber_name` (tatsächlicher Betreiber), in jeder Tabelle; Tabelle `dim_betreiber` als Nachschlagewerk (4.9) |
| 12 | Tabellennamen 3_gold | ✅ Vorsatz nach Art: `dim_` Stammdaten, `fct_` Ereignisse, `agg_` Verdichtungen, `map_` Verknüpfungen, `dash_` fertig gerechnet fürs Dashboard (Abschnitt 6) |
| 13 | Preisverlauf | ✅ `fct_preis`: Abschnitt je echter Preisänderung und realem Ladepunkt; `agg_preis_monat` daraus (4.7) |
| 14 | Private Ladepunkte | ✅ `zugang_hinweis` aus dem Standortnamen, zum Filtern in jeder Tabelle (4.10) |
| 15 | `usage_type` | ✅ nicht in 3_gold (nur `electricVehicle` oder leer); bleibt in 2_silver |
| 16 | Gesamtstände | ✅ erkennen; fehlende Ladepunkte werden `nicht_gemeldet`, Feed-Qualität in `dim_abo` (4.11) |
| 17 | Ladeleistung | ✅ Dashboard: Summe der Nennleistung je Ladepunkt; zusätzlich Kachel mit der von den Säulen gemeldeten Gesamtleistung (`max_power_kw_station`, ungeprüft). Begrenzte Leistung `max_power_kw_wirksam` nur in Gold (4.12) |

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

Übersicht; alle Spalten je Tabelle in 6.1–6.14 weiter unten.

| Tabelle | Herkunft | Ablage | Inhalt |
|---|---|---|---|
| `dim_abo` | config.toml, Abrufprotokoll, Silver `gesamtstaende` | `dim_abo.parquet` | Quelle, Abostart, Sammelanbieter ja/nein, dyn-Abo ja/nein, Feed-Qualität aus den Gesamtständen (4.11) |
| `fct_abruf_luecke` | Abrufprotokoll (dyn-Abos) | `fct_abruf_luecke.parquet` | Quelle, von, bis, Dauer (nur > 60 min) |
| `dim_ladepunkt` | **stat**; aktueller Status **dyn** (`status_quelle`: Angebot mit dyn-Abo, nicht ob Meldungen kommen) | `dim_ladepunkt.parquet` | ein Eintrag je realem Ladepunkt (`master_id` = EVSE-ID ohne `*`, sonst `quelle:point_id`): Stammdaten der Stammquelle, Betreiber mit `betreiber_id_herkunft` und `betreiber_name_quelle`, gemeldete `operator_id`/`operator_name`, Kreis, Bundesland, `geo_quelle`, Statusquelle (`status_quelle`, `status_point_id`), Anzahl/Liste der Quellen, `gemeldet`, `erstmals`, `entfernt`, `zugang_hinweis` (4.10), aktueller Status (`status_aktuell`, `status_kategorie`, `status_seit`) |
| `map_ladepunkt_zuordnung` | **stat** | `map_ladepunkt_zuordnung.parquet` | jede (quelle, point_id) → `master_id`, Betreiber, `ist_stammquelle`, `ist_statusquelle` (Betreiber mit dyn-Daten vor Sammelanbieter) |
| `dim_betreiber` | **stat** | `dim_betreiber.parquet` | je `betreiber_name`: Herkunft des Namens, Ladepunkte (gemeldet/gesamt), Betreiber-IDs, Quellen, Anzahl gemeldeter Namensvarianten und die 5 häufigsten |
| `fct_status_intervall` | **dyn** (`status_events`), Merkmale aus stat | `fct_status_intervall/datum=…/` | je Ladepunkt und Tag: Status, Kategorie, `seit` (echte Meldung), `von`/`bis` (an Mitternacht und Abostart geschnitten), `dauer_s`, `luecke_s`, `offen`, `letztes` |
| `fct_ladevorgang` | **dyn**, Merkmale aus stat, Preise dyn vor stat | `fct_ladevorgang/datum=…/` | Beginn, Ende, `dauer_min`, `laeuft`, `beginn_vor_abostart`, `charging_s`/`occupied_s`, `n_ueberbrueckt`, `plausibel`, `grund`, Preise zum Beginn (4.7); Datum = Tag des Beginns (frühestens Abostart) |
| `fct_preis` | **dyn + stat** (Silver `preise`, dyn vor stat) | `fct_preis.parquet` | je realem Ladepunkt ein Abschnitt je echter Preisänderung: `nr`, `gueltig_von`/`gueltig_bis`, `ist_aenderung`, Preisquelle (`quelle`, `point_id`, `preis_quelle` dyn/stat), kWh-, Minuten-, Blockier- und Grundpreis, `blockier_ab_min`, `blockier_bezug`, `tageszeitabhaengig` (12 Uhr), Betreiber, Kategorie, `zugang_hinweis` (4.7) |
| `agg_tag_ladepunkt` | **dyn**, Merkmale aus stat | `agg_tag_ladepunkt/datum=…/` | Anzahl (un)plausible Ladevorgänge, mittlere/mediane Dauer, Ladezeit h, `auslastung_pct` (belegt / (frei + belegt)), `ladend_pct`, Ausfall- und unbekannt-Stunden, `abdeckung_pct`, Sekunden je Kategorie, `tag_abgeschlossen` |
| `agg_stunde` | **dyn**, Merkmale aus stat | `agg_stunde.parquet` | je Tag, Stunde (Ortszeit), Kategorie und Zugangshinweis: Sekunden je Statuskategorie aller Statusquellen (ohne Dubletten), `n_ladepunkte` (6.14) |
| `agg_monat_ladepunkt` | **dyn**, Merkmale aus stat | `agg_monat_ladepunkt/monat=…/` | wie Tag, je Monat summiert; Dauer-Mittel/Median aus den Ladevorgängen des Monats |
| `agg_bestand_monat` | **stat** | `agg_bestand_monat.parquet` | je Monat (Stichtag Monatsende bzw. Stand), Quelle, Betreiber (ID + Name), Bundesland, Kategorie: Ladepunkte, AC, DC, Leistung kW, Typ 2 / CCS / CHAdeMO / Schuko, Zu- und Abgänge (erster Monat einer Quelle = Ausgangsbestand, ohne Zugänge), je `zugang_hinweis` |
| `agg_preis_monat` | **dyn + stat** (aus `fct_preis`) | `agg_preis_monat.parquet` | je Monat, Quelle, Betreiber (ID + Name), Kategorie: Ladepunkte, mit Preis, kWh-Preis Median/Min/Max, Anteil und Median Minutenpreis, Anteil/Median/ab-Minute/Bezug Blockiergebühr, Grundpreis, Anteil tageszeitabhängig, Preisänderungen, Änderung kWh-Median zum Vormonat; aus `fct_preis`, je `zugang_hinweis`, Preisänderungen je realem Ladepunkt (4.7) |
| `dash_ladepunkt` | aus `dim_ladepunkt` | `dash_ladepunkt.parquet` | Dashboard A im Langformat: Bestand aktuell und je Monatsende, KPIs (Ladepunkte, Ladestationen, Ladestandorte, Ladeleistung, Ø je Ladepunkt, Ladeleistung stationsbasiert) je Ladepunktart und Aufteilung nach Ladepunktart (6.13) |
| `dash_ladepunkt_rang` | aus `dim_ladepunkt` | `dash_ladepunkt_rang.parquet` | Dashboard A: Top 10 Betreiber, Datenanbieter und Betreiber je Datenanbieter nach Anzahl bzw. Ladeleistung (6.13) |
| `dash_ladepunkt_kreis` | aus `dim_ladepunkt` | `dash_ladepunkt_kreis.parquet` | Dashboard A, Karte: Anzahl und Ladeleistung je Kreis, absolut und je 10.000 Einwohner (6.13) |
| `dash_status` | aus `dim_ladepunkt`, `agg_tag_ladepunkt` | `dash_status.parquet` | Dashboard B im Langformat: Ø Zeit je Status je Ladepunkt-Tag und Ø Ladepunkte in Betrieb, gesamt, je Monat und Tag, 24 h, Tag (6–18 Uhr) oder Nacht (18–6 Uhr) (6.13) |
| `dash_status_gruppe` | aus `dim_ladepunkt`, `agg_tag_ladepunkt`, `dash_ladepunkt_rang` | `dash_status_gruppe.parquet` | Dashboard B: wie `dash_status` je Bundesland, Kreis und Betreiber, nur Zeitraum Gesamt (6.13) |
| `dash_status_betreiber` | aus `dim_ladepunkt`, `agg_tag_ladepunkt`, `dash_ladepunkt_rang` | `dash_status_betreiber.parquet` | Dashboard B, Rangliste: Anteil frei, belegt, außer Betrieb, unbekannt je Betreiber, Tageszeit und Ladepunktart, nur Zeitraum Gesamt (6.13) |
| `dash_status_stunde` | aus `agg_stunde` | `dash_status_stunde.parquet` | Dashboard B, Tagesverlauf: Anteil je Status an der erfassten Statuszeit je Stunde, für alle Tage, Mo–Fr, Sa–So und je Wochentag (6.13) |

Zwischenstände (nicht im Abgleich zum Laptop): `db/_dbt/` – Arbeits-DB `gold.duckdb` (alle Modelle, auch die
tagesweisen Tabellen über alle Tage), Dateiindex `status_dateien.parquet`, `dbt_target/` (Manifest, Logs).

Beispiel (DuckDB):
```sql
SELECT ladepunkt_kategorie, count(*) vorgaenge, median(dauer_min) median_min
FROM 'db/3_gold/fct_ladevorgang/*/*.parquet' WHERE plausibel AND ist_statusquelle GROUP BY 1;

SELECT betreiber_name, sum(ladepunkte) ladepunkte
FROM 'db/3_gold/agg_bestand_monat.parquet' WHERE monat = '2026-11' GROUP BY 1 ORDER BY 2 DESC LIMIT 20;
```

### Gemeinsame Spalten der Gold-Tabellen

Diese Spalten kommen in mehreren Tabellen vor und bedeuten überall dasselbe. Merkmale wie Betreiber, Kategorie und
Zugangshinweis stehen fertig in jeder Tabelle, damit man für die meisten Auswertungen keinen Join braucht. Herkunft:
**stat** = Stammdaten, **dyn** = Statusmeldungen, **abgeleitet** = in Gold berechnet.

| Spalte | Typ | Bedeutung | Herkunft |
|---|---|---|---|
| quelle | VARCHAR | Mobilithek-Angebot (Abo-Name ohne `_dyn`/`_stat`); heißt in 2_silver `betreiber` | Abo |
| point_id | VARCHAR | Ladepunkt-ID im Angebot; nur zusammen mit `quelle` eindeutig | stat / dyn |
| master_id | VARCHAR | realer Ladepunkt: EVSE-ID ohne Sonderzeichen in Großbuchstaben, sonst `quelle:point_id` (4.3) | abgeleitet |
| ist_statusquelle | BOOLEAN | diese Angebotszeile liefert die zählenden Statusdaten ihres realen Ladepunkts; ohne Dubletten auswerten: `WHERE ist_statusquelle` | abgeleitet |
| betreiber_id | VARCHAR | Betreiberkennung `CC*XXX` aus der EVSE-ID, sonst aus `point_id` bzw. `operator_id`; oft die einer Plattform (4.9) | stat |
| betreiber_name | VARCHAR | bereinigter Betreibername, für alle Quellen eines realen Ladepunkts gleich (4.9) | stat |
| ladepunkt_kategorie | VARCHAR | Leistungsklasse nach `max_power_kw`, `unbekannt` ohne Leistungsangabe (4.6) | stat |
| current_type | VARCHAR | `ac`, `dc` (selten `extendedG`) | stat |
| zugang_hinweis | VARCHAR | `privat / Mitarbeiter`, `eingeschränkt (Kunden, Firma, Fuhrpark)`, leer = kein Hinweis (4.10) | stat |

### 6.1 `dim_abo` – eine Zeile je Mobilithek-Angebot
Schlüssel: `quelle`

| Spalte | Typ | Bedeutung | Herkunft |
|---|---|---|---|
| quelle | VARCHAR | Mobilithek-Angebot | config.toml |
| abostart | TIMESTAMPTZ | erster Abruf des dyn-Abos mit Daten (HTTP 200); bleibt erhalten, auch wenn das Abrufprotokoll rotiert wird; leer ohne dyn-Daten | Abrufprotokoll |
| aggregator | BOOLEAN | Sammelanbieter (meldet Ladepunkte mehrerer Betreiber) | config.toml |
| dyn_abo | BOOLEAN | aktives dyn-Abo in der Konfiguration | config.toml |
| gesamtstand_je_tag | DOUBLE | vollständige Gesamtstände je Tag (letzte 7 Tage, frühestens ab 4.12.2026) | Silver `gesamtstaende` |
| gesamtstand_max_abstand_h | DOUBLE | längste Zeit ohne vollständigen Gesamtstand (h) | Silver `gesamtstaende` |
| gesamtstand_letzter | TIMESTAMPTZ | Abrufzeit des letzten vollständigen Gesamtstands | Silver `gesamtstaende` |
| gesamtstand_teilweise | INTEGER | als Gesamtstand gekennzeichnete Teilmeldungen | Silver `gesamtstaende` |
| gesamtstand_korrekturen | INTEGER | Statuswerte, die erst ein Gesamtstand geändert hat | Silver `gesamtstaende` |
| gesamtstand_nicht_gemeldet | INTEGER | Ladepunkte, die in einem Gesamtstand fehlten | Silver `gesamtstaende` |
| ohne_container | BOOLEAN | Pakete ohne `messageContainer` | Silver `gesamtstaende` |
| gesamtstand_bewertung | VARCHAR | `ok`, `zu selten`, `keine`, `falsch gekennzeichnet`, `ohne messageContainer`; leer = kein dyn-Abo oder unter 6 h beobachtet (4.11) | Silver `gesamtstaende` |

### 6.2 `fct_abruf_luecke` – eine Zeile je Abruflücke über 60 Minuten
Schlüssel: (`quelle`, `von`)

| Spalte | Typ | Bedeutung | Herkunft |
|---|---|---|---|
| quelle | VARCHAR | Mobilithek-Angebot (nur dyn-Abos) | Abrufprotokoll |
| von | TIMESTAMPTZ | letzter erfolgreicher Abruf (HTTP 200, 204 oder 304) vor der Lücke | Abrufprotokoll |
| bis | TIMESTAMPTZ | nächster erfolgreicher Abruf; bei einer noch offenen Lücke der Stand | Abrufprotokoll |
| dauer_min | DOUBLE | Länge der Lücke in Minuten | abgeleitet |

### 6.3 `dim_ladepunkt` (stat, aktueller Status dyn) – eine Zeile je realem Ladepunkt
Schlüssel: `master_id`. Stammdaten stammen aus der Stammquelle (gemeldet vor entfernt, Betreiber vor Sammelanbieter).
Der aktuelle Status (`status_…`) stammt aus dem offenen Abschnitt in `fct_status_intervall` desselben Laufs; `dim_ladepunkt`
wird deshalb als letztes Modell gebaut. Nur Ladepunkte in Betrieb: `WHERE gemeldet AND status_kategorie IN ('frei', 'belegt')`.

| Spalte | Typ | Bedeutung | Herkunft |
|---|---|---|---|
| master_id | VARCHAR | realer Ladepunkt (siehe gemeinsame Spalten) | abgeleitet |
| evse_id | VARCHAR | EVSE-ID wie gemeldet; leer, wenn die Quelle keine liefert (dann steht sie oft in `point_id`) | stat |
| quelle, point_id, station_id, site_id | VARCHAR | Stammquelle und ihre IDs für Ladepunkt, Säule und Standort | stat |
| gemeldet | BOOLEAN | in der letzten Stammdaten-Lieferung mindestens einer Quelle enthalten | stat |
| erstmals | TIMESTAMPTZ | erste Lieferung durch irgendeine Quelle | stat |
| entfernt | TIMESTAMPTZ | ab hier in keiner Quelle mehr geliefert; nur bei `gemeldet = false` | stat |
| current_type, max_power_kw | VARCHAR, DOUBLE | Stromart und höchste Ladeleistung in kW | stat |
| max_power_kw_wirksam | DOUBLE | Nennleistung, anteilig begrenzt auf die Gesamtleistung der Säule, wenn plausibel (4.12); leer ohne Leistungsangabe | abgeleitet |
| max_power_kw_station | DOUBLE | Nennleistung, anteilig auf die gemeldete Gesamtleistung der Säule umgerechnet, ohne Plausibilitätsprüfung (4.12); ohne Gesamtleistung = Nennleistung; leer ohne Leistungsangabe | abgeleitet |
| ladepunkt_kategorie | VARCHAR | Leistungsklasse (4.6) | abgeleitet |
| connectors | VARCHAR | Steckertypen, kommagetrennt (`iec62196T2`, `iec62196T2COMBO`, `chademo`, `domesticF` …) | stat |
| number_of_connectors | INTEGER | Anzahl Stecker | stat |
| betreiber_id | VARCHAR | Betreiberkennung (4.9) | stat |
| betreiber_id_herkunft | VARCHAR | woraus `betreiber_id` stammt: `evse`, `point_id` oder `operator_id` | abgeleitet |
| betreiber_name | VARCHAR | bereinigter Betreibername (4.9) | stat |
| betreiber_name_quelle | VARCHAR | wie der Name entstand: `korrektur`, `gemeldet`, `id` oder `quelle` (4.9) | abgeleitet |
| operator_id, operator_name | VARCHAR | Betreiber wie gemeldet (Säule vor Standort) | stat |
| site_name | VARCHAR | Standortname | stat |
| zugang_hinweis | VARCHAR | aus `site_name` (4.10) | abgeleitet |
| street, postcode, city, lat, lon | VARCHAR, DOUBLE | Adresse und Koordinaten (Säule vor Standort) | stat |
| kreis_id, kreis, bundesland_id, bundesland | VARCHAR | NUTS-3-Kreis und Bundesland (NUTS 2024, 4.8) | abgeleitet |
| geo_quelle | VARCHAR | `koordinaten` (Punkt im Kreis), `naechster_punkt` (knapp außerhalb, z. B. Küste), `nuts_gemeldet`, leer = unbekannt | abgeleitet |
| bnetza_id | VARCHAR | Kennung der Säule bei der Bundesnetzagentur, wenn gemeldet | stat |
| aggregator | BOOLEAN | Stammquelle ist ein Sammelanbieter | config.toml |
| status_quelle, status_point_id | VARCHAR | Angebot (und dessen ID), dessen dyn-Daten für diesen Ladepunkt zählen. Sagt nur, dass ein dyn-Abo besteht, nicht ob tatsächlich Meldungen kommen | abgeleitet |
| status_aktuell | VARCHAR | aktueller Statuswert der Statusquelle (`available`, `charging`, `outOfOrder` …); leer = keine Statusdaten | dyn |
| status_kategorie | VARCHAR | Kategorie des aktuellen Status: `frei`, `belegt`, `ausser_betrieb`, `unbekannt` (4.1); leer = keine Statusdaten | dyn |
| status_seit | TIMESTAMPTZ | seit wann der aktuelle Status gilt (Zeitpunkt der Meldung) | dyn |
| n_quellen, quellen | BIGINT, VARCHAR | Anzahl und Liste der Angebote, die diesen Ladepunkt melden | abgeleitet |

### 6.4 `map_ladepunkt_zuordnung` (stat) – eine Zeile je Ladepunkt eines Angebots
Schlüssel: (`quelle`, `point_id`). Auch entfernte Ladepunkte.

| Spalte | Typ | Bedeutung | Herkunft |
|---|---|---|---|
| quelle, point_id | VARCHAR | Angebotszeile | stat |
| master_id | VARCHAR | zugehöriger realer Ladepunkt | abgeleitet |
| evse_id | VARCHAR | EVSE-ID wie gemeldet | stat |
| ladepunkt_kategorie | VARCHAR | Leistungsklasse dieser Angebotszeile | abgeleitet |
| aggregator | BOOLEAN | Angebot ist ein Sammelanbieter | config.toml |
| gemeldet | BOOLEAN | in der letzten Lieferung dieses Angebots enthalten | stat |
| hat_dyn | BOOLEAN | Angebot hat ein dyn-Abo mit Abostart | Abo |
| ist_stammquelle | BOOLEAN | liefert die Stammdaten des realen Ladepunkts (genau eine je `master_id`) | abgeleitet |
| ist_statusquelle | BOOLEAN | liefert die Statusdaten (höchstens eine je `master_id`; Betreiber vor Sammelanbieter) | abgeleitet |
| betreiber_id, betreiber_name | VARCHAR | Betreiber des realen Ladepunkts | stat |

### 6.5 `dim_betreiber` (stat) – eine Zeile je Betreibername
Schlüssel: `betreiber_name`

| Spalte | Typ | Bedeutung | Herkunft |
|---|---|---|---|
| betreiber_name | VARCHAR | bereinigter Betreibername | stat |
| betreiber_name_quelle | VARCHAR | wie der Name entstand (kommagetrennt, wenn mehrere Wege) | abgeleitet |
| ladepunkte_gemeldet, ladepunkte | BIGINT | reale Ladepunkte des Betreibers, gemeldet bzw. insgesamt | abgeleitet |
| betreiber_ids | VARCHAR | vorkommende Betreiberkennungen, kommagetrennt | stat |
| quellen | VARCHAR | Stammquellen (Angebote), kommagetrennt | stat |
| namen_varianten | BIGINT | Anzahl gemeldeter Schreibweisen (aktive Ladepunkte der Stammquelle) | stat |
| namen_beispiele | VARCHAR | die fünf häufigsten Schreibweisen, getrennt durch ` \| ` | stat |

### 6.6 `fct_status_intervall` (dyn) – eine Zeile je Statusabschnitt einer Angebotszeile und Tag
Schlüssel: (`datum`, `quelle`, `point_id`, `von`). Partition `datum=JJJJ-MM-TT/`. Abschnitte sind an Mitternacht
(Europe/Berlin) und am Abostart geschnitten; ein über Mitternacht reichender Status hat je Tag eine Zeile.

| Spalte | Typ | Bedeutung | Herkunft |
|---|---|---|---|
| quelle, point_id, betreiber_id, betreiber_name, ladepunkt_kategorie, zugang_hinweis | siehe oben | gemeinsame Spalten (Abschnitt „Gemeinsame Spalten der Gold-Tabellen“) | |
| datum | DATE | Kalendertag (Europe/Berlin) | abgeleitet |
| status | VARCHAR | Statuswert wie gemeldet (`available`, `charging`, `occupied`, `outOfOrder` …) | dyn |
| kategorie | VARCHAR | `frei`, `belegt`, `ausser_betrieb`, `unbekannt` (4.1) | dyn |
| operation_status | VARCHAR | Betriebszustand, wenn gemeldet (`inOperation`, `technicalDefect` …) | dyn |
| seit | TIMESTAMPTZ | Zeitpunkt der Meldung (`last_updated`), die diesen Status gesetzt hat; über Mitternacht gleich | dyn |
| von, bis | TIMESTAMPTZ | Abschnitt innerhalb des Tages; `von` = später von `seit`, Tagesbeginn und Abostart | abgeleitet |
| dauer_s | DOUBLE | Länge des Abschnitts in Sekunden | abgeleitet |
| luecke_s | DOUBLE | davon Sekunden in Abruflücken (6.2) | abgeleitet |
| offen | BOOLEAN | reicht bis zum Stand und kann sich noch verlängern | abgeleitet |
| letztes | BOOLEAN | letzter Abschnitt der Angebotszeile an diesem Tag (Übertrag in den Folgetag) | abgeleitet |

### 6.7 `fct_ladevorgang` (dyn) – eine Zeile je Ladevorgang
Schlüssel: (`quelle`, `point_id`, `beginn`). Partition `datum=…/` = Tag des Beginns (frühestens Abostart). Regeln
in 4.4 und 4.5; Preise zum Beginn nach 4.7.

| Spalte | Typ | Bedeutung | Herkunft |
|---|---|---|---|
| master_id, ist_statusquelle, quelle, point_id, betreiber_id, betreiber_name, ladepunkt_kategorie, current_type, zugang_hinweis | siehe oben | gemeinsame Spalten (Abschnitt „Gemeinsame Spalten der Gold-Tabellen“) | |
| datum | DATE | Tag des Beginns, frühestens der Tag des Abostarts | abgeleitet |
| beginn | TIMESTAMPTZ | erste Meldung `charging`/`occupied` der Folge (kann vor dem Abostart liegen) | dyn |
| ende | TIMESTAMPTZ | erste Meldung danach mit anderem Status; leer, solange er läuft | dyn |
| dauer_min | DOUBLE | Dauer in Minuten (nur abgeschlossene) | abgeleitet |
| laeuft | BOOLEAN | noch nicht beendet | abgeleitet |
| beginn_vor_abostart | BOOLEAN | lief schon beim ersten Abruf; Dauer trotzdem ab dem echten Beginn | abgeleitet |
| charging_s, occupied_s | DOUBLE | Sekunden mit Status `charging` bzw. `occupied` | dyn |
| n_ueberbrueckt | BIGINT | Anzahl überbrückter Unterbrechungen unter 2 Minuten | abgeleitet |
| status_werte | VARCHAR | vorkommende Statuswerte, sortiert und kommagetrennt | dyn |
| luecke_s | DOUBLE | Sekunden in Abruflücken | abgeleitet |
| grund | VARCHAR | warum nicht gezählt: `zu_kurz` (< 2 min), `luecke`, `laeuft`; leer = plausibel | abgeleitet |
| plausibel | BOOLEAN | zählt als Ladevorgang (`grund` leer) | abgeleitet |
| preis_quelle | VARCHAR | Herkunft der Preise: `dyn` oder `stat`; leer ohne bekannten Preis | dyn / stat |
| kwh_preis | DOUBLE | Preis je kWh zum Beginn, wie gemeldet | dyn / stat |
| minuten_preis | DOUBLE | Preis je Minute ab Minute 0 | dyn / stat |
| blockier_preis, blockier_ab_min | DOUBLE, INTEGER | Blockiergebühr (4.7) und die Minute X, ab der sie gilt | dyn / stat |
| blockier_bezug | VARCHAR | wovon aus X zählt: `Ladebeginn`, `Ladeende`, `ohne Laden` (4.7); leer = keine Blockiergebühr | dyn / stat |
| grundpreis | DOUBLE | Grundpreis bzw. Pauschale je Ladevorgang | dyn / stat |
| tageszeitabhaengig | BOOLEAN | Preis hängt von der Uhrzeit ab; die Werte gelten zur Uhrzeit des Beginns | dyn / stat |

### 6.8 `fct_preis` (stat + dyn) – eine Zeile je Preisabschnitt eines realen Ladepunkts
Schlüssel: (`master_id`, `nr`). Regeln in 4.7.

| Spalte | Typ | Bedeutung | Herkunft |
|---|---|---|---|
| master_id, betreiber_id, betreiber_name, ladepunkt_kategorie, current_type, zugang_hinweis | siehe oben | gemeinsame Spalten (Abschnitt „Gemeinsame Spalten der Gold-Tabellen“) | |
| nr | BIGINT | laufende Nummer des Abschnitts je Ladepunkt (1 = erster bekannter Preis) | abgeleitet |
| gueltig_von | TIMESTAMPTZ | ab hier gilt der Preis; der erste Abschnitt gilt auch für die Zeit davor | dyn / stat |
| gueltig_bis | TIMESTAMPTZ | Beginn des nächsten Abschnitts; leer = gilt noch | abgeleitet |
| ist_aenderung | BOOLEAN | echte Preisänderung (`nr` > 1, gleiche Herkunft wie davor); der einmalige Wechsel von stat zu dyn zählt nicht | abgeleitet |
| quelle, point_id | VARCHAR | Preisquelle: die Stammquelle, wenn sie Preise liefert, sonst die Statusquelle | dyn / stat |
| preis_quelle | VARCHAR | `dyn` oder `stat` | dyn / stat |
| kwh_preis, minuten_preis, blockier_preis, blockier_ab_min, blockier_bezug, grundpreis | DOUBLE, INTEGER, VARCHAR | wie in 6.7, Werte um 12 Uhr Ortszeit | dyn / stat |
| tageszeitabhaengig | BOOLEAN | es gibt Preiszeilen mit Tageszeitfenster | dyn / stat |

### 6.9 `agg_tag_ladepunkt` (dyn) – eine Zeile je Angebotszeile und Tag
Schlüssel: (`datum`, `quelle`, `point_id`). Partition `datum=…/`. Nur Angebotszeilen mit Statusdaten an diesem Tag.

| Spalte | Typ | Bedeutung | Herkunft |
|---|---|---|---|
| master_id, ist_statusquelle, quelle, point_id, betreiber_id, betreiber_name, ladepunkt_kategorie, current_type, zugang_hinweis | siehe oben | gemeinsame Spalten (Abschnitt „Gemeinsame Spalten der Gold-Tabellen“) | |
| datum | DATE | Kalendertag (Europe/Berlin) | abgeleitet |
| n_ladevorgaenge | BIGINT | plausible Ladevorgänge mit Beginn an diesem Tag | dyn |
| n_unplausibel | BIGINT | nicht gezählte Ladevorgänge (auch laufende) | dyn |
| dauer_mittel_min, dauer_median_min | DOUBLE | Mittelwert und Median der Dauer plausibler Ladevorgänge | dyn |
| ladezeit_h | DOUBLE | Summe der Dauer plausibler Ladevorgänge in Stunden | dyn |
| auslastung_pct | DOUBLE | `belegt_s` / (`frei_s` + `belegt_s`) in % | dyn |
| ladend_pct | DOUBLE | `ladend_s` / (`frei_s` + `belegt_s`) in % | dyn |
| ausfall_h, unbekannt_h | DOUBLE | Stunden mit Kategorie `ausser_betrieb` bzw. `unbekannt` | dyn |
| abdeckung_pct | DOUBLE | (`erfasst_s` − `luecke_s`) / `tag_s` in %: Anteil des Tages mit verlässlichem Status | dyn |
| frei_s, belegt_s, ausser_betrieb_s, unbekannt_s | DOUBLE | Sekunden je Statuskategorie | dyn |
| ladend_s | DOUBLE | Sekunden mit Status `charging` oder `occupied` (Teil von `belegt_s`) | dyn |
| erfasst_s | DOUBLE | Sekunden mit bekanntem Status (Summe aller Abschnitte) | dyn |
| luecke_s | DOUBLE | davon Sekunden in Abruflücken | abgeleitet |
| tag_s | DOUBLE | Länge des Tages in Sekunden (laufender Tag: bis zum Stand; Zeitumstellung: 23 bzw. 25 h) | abgeleitet |
| n_statuswechsel | BIGINT | Abschnitte, die an diesem Tag mit einer Meldung beginnen | dyn |
| tag_abgeschlossen | BOOLEAN | der Tag liegt vollständig vor dem Stand | abgeleitet |
| frei_6_18_s, belegt_6_18_s, ausser_betrieb_6_18_s, unbekannt_6_18_s | DOUBLE | Sekunden je Statuskategorie zwischen 6 und 18 Uhr (Europe/Berlin) | dyn |
| fenster_6_18_s | DOUBLE | Länge des Fensters 6–18 Uhr in Sekunden (43.200; laufender Tag bis zum Stand) | abgeleitet |

### 6.10 `agg_monat_ladepunkt` (dyn) – eine Zeile je Angebotszeile und Monat
Schlüssel: (`monat`, `quelle`, `point_id`). Partition `monat=JJJJ-MM/`. Summen aus 6.9; Dauer-Kennzahlen aus den
plausiblen Ladevorgängen des Monats.

| Spalte | Typ | Bedeutung | Herkunft |
|---|---|---|---|
| master_id, ist_statusquelle, quelle, point_id, betreiber_id, betreiber_name, ladepunkt_kategorie, current_type, zugang_hinweis | siehe oben | gemeinsame Spalten (Abschnitt „Gemeinsame Spalten der Gold-Tabellen“) | |
| monat | VARCHAR | `JJJJ-MM` | abgeleitet |
| n_tage | BIGINT | Tage mit Statusdaten im Monat | dyn |
| n_ladevorgaenge, n_unplausibel, ladezeit_h | DOUBLE | Summen der Tageswerte | dyn |
| dauer_mittel_min, dauer_median_min | DOUBLE | aus den plausiblen Ladevorgängen des Monats (nicht aus den Tageswerten gemittelt) | dyn |
| auslastung_pct, ladend_pct, ausfall_h, unbekannt_h, abdeckung_pct | DOUBLE | wie in 6.9, aus den Monatssummen | dyn |
| frei_s, belegt_s, ladend_s, ausser_betrieb_s, unbekannt_s, erfasst_s, luecke_s | DOUBLE | Summen der Tageswerte | dyn |
| zeit_s | DOUBLE | Summe von `tag_s` (Länge des erfassten Monats) | abgeleitet |

### 6.11 `agg_bestand_monat` (stat) – eine Zeile je Monat, Quelle, Betreiber, Bundesland, Kategorie und Zugangshinweis
Schlüssel: alle Spalten bis `zugang_hinweis`. Gezählt werden reale Ladepunkte, die zum Stichtag in mindestens einer
Quelle geliefert wurden; `quelle` ist die Stammquelle. Merkmale (Betreiber, Bundesland, Kategorie) nach heutigem Stand.

| Spalte | Typ | Bedeutung | Herkunft |
|---|---|---|---|
| monat | VARCHAR | `JJJJ-MM` | abgeleitet |
| stichtag | TIMESTAMPTZ | Monatsende; im laufenden Monat der Stand | abgeleitet |
| quelle, betreiber_id, betreiber_name, ladepunkt_kategorie, zugang_hinweis | VARCHAR | Gruppierung (gemeinsame Spalten) | stat |
| bundesland | VARCHAR | Bundesland, `unbekannt` ohne Zuordnung | abgeleitet |
| ladepunkte | INTEGER | Bestand zum Stichtag | stat |
| ac, dc | INTEGER | davon mit Wechsel- bzw. Gleichstrom | stat |
| leistung_kw | DOUBLE | Summe der Ladeleistung | stat |
| typ2, ccs, chademo, schuko | INTEGER | Ladepunkte mit diesem Stecker (ein Ladepunkt kann mehrere haben) | stat |
| zugaenge, abgaenge | INTEGER | neu bzw. nicht mehr geliefert gegenüber dem Vormonat; im ersten Monat einer Quelle keine Zugänge (Ausgangsbestand) | stat |

### 6.12 `agg_preis_monat` (stat + dyn) – eine Zeile je Monat, Quelle, Betreiber, Kategorie und Zugangshinweis
Schlüssel: alle Spalten bis `zugang_hinweis`. Preis je realem Ladepunkt zum Stichtag aus `fct_preis` (6.8).

| Spalte | Typ | Bedeutung | Herkunft |
|---|---|---|---|
| monat, stichtag | VARCHAR, TIMESTAMPTZ | wie in 6.11 | abgeleitet |
| quelle, betreiber_id, betreiber_name, ladepunkt_kategorie, zugang_hinweis | VARCHAR | Gruppierung (gemeinsame Spalten) | stat |
| ladepunkte | BIGINT | Bestand zum Stichtag | stat |
| mit_preis | BIGINT | davon mit bekanntem Preis | dyn / stat |
| kwh_median, kwh_min, kwh_max | DOUBLE | kWh-Preis über die Ladepunkte mit Preis | dyn / stat |
| minutenpreis_anteil_pct, minutenpreis_median | DOUBLE | Anteil (%) mit Minutenpreis ab Minute 0 und dessen Median | dyn / stat |
| blockier_anteil_pct, blockier_median, blockier_ab_min_median | DOUBLE | Anteil (%) mit Blockiergebühr, ihr Median und der Median der Minute, ab der sie gilt | dyn / stat |
| blockier_bezug | VARCHAR | häufigster Bezug der Blockiergebühr in der Gruppe (4.7) | dyn / stat |
| grundpreis_median | DOUBLE | Median des Grundpreises (nur Ladepunkte mit Grundpreis über 0) | dyn / stat |
| tageszeit_anteil_pct | DOUBLE | Anteil (%) mit tageszeitabhängigem Preis | dyn / stat |
| preisaenderungen | INTEGER | echte Preisänderungen (`fct_preis.ist_aenderung`) mit Beginn im Monat | abgeleitet |
| kwh_median_aenderung | DOUBLE | Änderung des kWh-Medians gegenüber dem Vormonat derselben Gruppe | abgeleitet |

### 6.13 `dash_ladepunkt`, `dash_ladepunkt_rang`, `dash_ladepunkt_kreis`, `dash_status`, `dash_status_gruppe`, `dash_status_betreiber`, `dash_status_stunde` – fertig gerechnet für das Dashboard
Langformat: jede Kombination der Dashboard-Filter ist eine Zeile mit fertigem `wert`; das Dashboard filtert nur.
Modelle in `etl/gold_dbt/models/dashboard/`, bei jedem Gold-Lauf neu (Tag `nach_tagesweise`). Ladepunktart: NLP bis
22 kW, SLP über 22 bis 149 kW, HPC ab 150 kW, `unbekannt` ohne Leistungsangabe (Makro `ladepunktart`). Rechenregeln
und Anzeige im Dashboard-Ordner (`specs_views.md`, `specs_dashboard.md`, nicht im Repo); Test `tests/dashboard_summen.sql`
(Teile ergeben das Ganze).

| Tabelle | Spalten |
|---|---|
| `dash_ladepunkt` | `datenstand` (`aktuell`, `MM-JJJJ`), `stichtag`, `anzeige` (`KPI`, `nach Ladepunktart`), `ladepunktart` (bei KPI der Filter: `Gesamt`, `NLP`, `SLP`, `HPC`), `kennzahl` (KPI: `Ladepunkte`, `Ladestationen`, `Ladestandorte`, `Ladeleistung`, `Ladeleistung je Ladepunkt`, `Ladeleistung stationsbasiert` (nur absolut, in jeder Ladepunktart der Gesamtwert); sonst `Anzahl`, `Ladeleistung`), `metrik` (`absolut`, `anteilig`), `einheit`, `wert`, `datenstand_sort`, `ladepunktart_sort`, `stand` (Gold-Lauf, Ortszeit) |
| `dash_ladepunkt_rang` | `datenstand`, `ladepunktart` (Filter), `gruppe` (`Betreiber`, `Datenanbieter`, `Betreiber je Datenanbieter`), `datenanbieter` (nur bei `Betreiber je Datenanbieter`), `name`, `rang` (1–10), `kennzahl`, `metrik`, `einheit`, `wert`, `ladepunktart_sort` |
| `dash_ladepunkt_kreis` | `datenstand`, `ladepunktart` (Filter), `kreis_id`, `kreis`, `bundesland`, `einwohner`, `einwohner_stichtag`, `kennzahl` (`Anzahl`, `Ladeleistung`), `metrik` (`absolut`, `je 10.000 Einwohner`), `einheit`, `wert` (alle 400 Kreise, ohne Ladepunkt 0), `ladepunktart_sort` |
| `dash_status` | `zeitraum` (`Gesamt`, `Monat`, `Tag`), `monat` (`MM-JJJJ`, bei Gesamt leer), `datum`, `tageszeit` (`24 h`, `Tag (6–18 Uhr)`, `Nacht (18–6 Uhr)`), `ladepunktart`, `status` (`in Betrieb`, `frei`, `belegt`, `außer Betrieb`, `unbekannt`), `metrik`, `einheit`, `wert`, `monat_abgeschlossen`, `monat_beginn`, `tageszeit_sort`, `ladepunktart_sort`, `status_sort`, `erster_tag`, `letzter_tag`, `stand` (Ortszeit) |
| `dash_status_gruppe` | `gruppe` (`Bundesland`, `Kreis`, `Betreiber`), `id` (NUTS-Code, bei Betreiber leer), `name`, `bundesland` (bei Bundesland und Kreis), `rang_anzahl`, `rang_leistung` (nur Betreiber, 1–10), `tageszeit`, `ladepunktart`, `status`, `metrik`, `einheit`, `wert`, `bestand` (Ø Ladepunkte je Tag), `ladepunktart_sort`, `tageszeit_sort`, `status_sort`, `erster_tag`, `letzter_tag`, `stand` (Ortszeit) |
| `dash_status_betreiber` | `betreiber` (alle Betreiber, auch `ohne Angabe`), `tageszeit`, `ladepunktart` (`Gesamt`, `NLP`, `SLP`, `HPC`, `unbekannt`), `bestand` (Ø Ladepunkte je Tag), `frei_pct`, `belegt_pct`, `ausser_pct`, `unbekannt_pct` (Anteil an der Tageszeit, zeitgewichtet), `rang_anzahl`, `rang_leistung` (Top 10 je Ladepunktart wie in A, sonst leer), `ladepunktart_sort`, `tageszeit_sort`, `erster_tag`, `letzter_tag`, `stand` (Ortszeit) |
| `dash_status_stunde` | `tage` (`alle Tage`, `Mo–Fr`, `Sa–So`, `Montag` … `Sonntag`), `tage_sort`, `stunde` (0–23, Ortszeit), `ladepunktart`, `status` (`frei`, `belegt`, `außer Betrieb`, `unbekannt`), `einheit` (`%`), `wert`, `n_tage`, `ladepunktart_sort`, `status_sort`, `erster_tag`, `letzter_tag`, `stand` (Ortszeit) |

- Basis von A ist das Zwischenmodell `int_dash_bestand` (eine Zeile je Datenstand und Ladepunkt, kein Export).
  Ladeleistung und Ladepunktart nach Nennleistung `max_power_kw`; KPI `Ladeleistung stationsbasiert` =
  `max_power_kw_station` (ungeprüft, 4.12).
  Datenanbieter = Stammquelle des Ladepunkts (`quelle`), Anzeigename aus `etl/ref/datenanbieter.csv` (von Hand
  gepflegt; fehlt ein Eintrag, steht `quelle`). Kreis aus `dim_ladepunkt.kreis_id`.
- Einwohner je Kreis aus `etl/ref/einwohner_nuts3_de.csv` (Eurostat `demo_r_pjanaggr3`, Stichtag 1. Januar; neu
  erzeugen mit `etl/ref/make_einwohner_ref.py`, sobald Eurostat ein neues Jahr für alle Kreise hat). Alle Monatsstände
  rechnen mit demselben Stichtag.

- `dash_status` beginnt am Tag `dashboard_ab` (dbt-Variable, 30.11.2026; der 29.11. ist nur teilweise erfasst) und
  enthält nur abgeschlossene Tage. Ladepunkte im Bestand ohne Statusdaten zählen als `unbekannt`.
- `in Betrieb` (nur `24 h`): Summe über alle Ladepunkt-Tage von (frei + belegt) / Tageslänge, geteilt durch die
  Anzahl Tage; anteilig geteilt durch den Ø Bestand.
- Nacht = 0–6 und 18–24 Uhr desselben Kalendertags, gerechnet als ganzer Tag minus 6–18 Uhr (an Tagen mit
  Zeitumstellung 11 bzw. 13 h).
- `dash_status_gruppe`: Rechnung wie `dash_status` (gemeinsame Basis `int_dash_status_lt`, nicht gespeichert), nur
  Zeitraum Gesamt. Betreiber einzeln: Top 10 nach Anzahl Ladepunkte und Top 10 nach Ladeleistung
  (`dash_ladepunkt_rang`, `aktuell`, `Gesamt`), der Rest als `übrige Betreiber`. Region und Betreiber ohne Historie.
  Ohne Region: `ohne Angabe` (bei `Kreis` je Bundesland eine Zeile). `in Betrieb` absolut teilt durch alle Tage, die
  Summe über eine Gruppe ergibt den Gesamtwert; sonst ergibt das mit `bestand` gewichtete Mittel den Gesamtwert.
- `dash_status_betreiber`: gleiche Basis und Rechnung wie `dash_status_gruppe`, aber alle Betreiber (nicht nur Top 10),
  nur Zeitraum Gesamt, je Tageszeit und Ladepunktart (`Gesamt` = alle Arten). Die Mindestgröße der Rangliste
  (100 Ø Ladepunkte der gewählten Art, höchstens 50 % unbekannte Zeit) wendet die Seite an, nicht das Modell.
  `rang_anzahl` und `rang_leistung` stammen je Ladepunktart aus `dash_ladepunkt_rang` (`aktuell`, absolut) und
  ordnen die Top 10 der Grafik „Größte Betreiber“; die Reihenfolge hängt nicht von der Tageszeit ab.
- `dash_status_stunde`: dieselben Tage wie `dash_status`, aber nur Statusquellen. `wert` = Sekunden der Kategorie /
  erfasste Sekunden (alle vier Kategorien) in %, über alle Tage der Gruppe zusammengezählt; Ladepunkte ohne
  Statusdaten zählen nicht mit. Feiertage zählen wie ihr Wochentag.

### 6.14 `dash_ladevorgang`, `dash_ladevorgang_region`, `dash_ladevorgang_betreiber` – Ladevorgänge im Dashboard
Zeitraum Gesamt über alle abgeschlossenen Tage ab `dashboard_ab`, nur Statusquellen. Zwischenmodelle `int_dash_ladetag`
(Ladepunkt-Tag mit `n_ladevorgaenge` aus 6.9) und `int_dash_ladevorgang` (plausible Zeilen aus 6.7), kein Export.
Region, Betreiber und Ladepunktart aus `dim_ladepunkt`, ohne Historie.

| Tabelle | Spalten |
|---|---|
| `dash_ladevorgang` | `anzeige` (`Wert`, `Verteilung`), `kennzahl` (`Ladevorgänge`, `Ladevorgangsdauer`), `ladepunktart` (`Gesamt`, `NLP`, `SLP`, `HPC`), `masz` (Wert: `Anzahl`, `Anteil`, `je Ladepunkt und Tag` bzw. `Median`, `Mittel` in Minuten; Verteilung: `absolut`, `anteilig`), `klasse`, `klasse_sort` (nur Verteilung), `wert`, `ladepunktart_sort`, `erster_tag`, `letzter_tag`, `stand` (Ortszeit) |
| `dash_ladevorgang_region` | `ebene` (`Deutschland`, `Bundesland`, `Kreis`), `id` (NUTS-Code, `DE`), `name`, `ladepunktart`, `n_ladevorgaenge`, `lp_tage`, `bestand` (Ø Ladepunkte mit Statusdaten je Tag), `je_lp_tag`, `dauer_median_min`, `dauer_mittel_min`, `ladepunktart_sort` |
| `dash_ladevorgang_betreiber` | `betreiber`, `ladepunktart`, `rang_anzahl`, `rang_leistung` (Top 10 wie in A), `n_ladevorgaenge`, `lp_tage`, `je_lp_tag`, `dauer_median_min`, `dauer_mittel_min`, `anteil_status_pct` (Ladepunkt-Tage mit Statusdaten / (gemeldete Ladepunkte × Tage)), `ladepunktart_sort` |

- Mediane lassen sich nicht zusammenfassen, deshalb stehen alle Gebietsebenen fertig in der Tabelle. Die Mindestgröße
  der Karte (30 Ladepunkte mit Statusdaten je Tag) wendet die Seite an.

### 6.15 `agg_stunde` (dyn) – eine Zeile je Tag, Stunde, Kategorie und Zugangshinweis
Schlüssel: (`stunde_beginn`, `ladepunkt_kategorie`, `zugang_hinweis`). Eine Datei (klein, ~400 Zeilen je Tag). Nur
Statusquellen (`ist_statusquelle`); Abschnitte aus 6.6 an vollen Stunden geteilt. Kategorie und Zugangshinweis der
Stammquelle (wie `dim_ladepunkt`). Summe über die Stunden eines Tages = Sekunden je Kategorie der Statusquellen in 6.9.

| Spalte | Typ | Bedeutung | Herkunft |
|---|---|---|---|
| datum | DATE | Kalendertag (Europe/Berlin) | abgeleitet |
| stunde_beginn | TIMESTAMPTZ | Beginn der Stunde; am Tag der Zeitumstellung im Herbst gibt es die Stunde 2 zweimal, im Frühjahr fehlt sie | abgeleitet |
| stunde | INTEGER | Stunde in Ortszeit (0–23) | abgeleitet |
| ladepunkt_kategorie, zugang_hinweis | VARCHAR | gemeinsame Spalten | stat |
| n_ladepunkte | BIGINT | Angebotszeilen mit erfasstem Status in dieser Stunde | dyn |
| frei_s, belegt_s, ausser_betrieb_s, unbekannt_s | DOUBLE | Sekunden je Statuskategorie | dyn |
| erfasst_s | DOUBLE | Summe der vier Kategorien | dyn |
| stunde_s | DOUBLE | Länge der Stunde (3.600; laufende Stunde bis zum Stand) | abgeleitet |
| stunde_abgeschlossen, tag_abgeschlossen | BOOLEAN | Stunde bzw. Tag liegt vollständig vor dem Stand | abgeleitet |
