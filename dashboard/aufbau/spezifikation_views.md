# Dashboard-Views: Spezifikation

Stand: 04.12.2026

Aggregierte Views für ein Dashboard, das sich nach jedem Sync von selbst aktualisiert. Die Views lesen Gold
(`db/3_gold`) und rechnen alle Werte fertig vor. Das Dashboard filtert nur und aggregiert nicht selbst. Welches
Dashboard-Werkzeug zum Einsatz kommt, wird erst entschieden, wenn die Views fertig sind.

| Bereich | View | Inhalt |
|---|---|---|
| A | `v_ladepunkt` | Bestand an Ladepunkten, Ladestationen und Ladestandorten: Anzahl und Ladeleistung |
| B | `v_status` | Status frei, belegt, außer Betrieb, unbekannt |
| C | `v_ladevorgang` | Ladevorgänge: Anzahl und Dauer |
| D | `v_datenqualitaet` | Aussagekraft der Daten (Abdeckung als KPIs) |

---

## 1. Grundregeln für alle Views

### Ort

- Die Views liegen auf der VM in einer eigenen DuckDB-Datei, z. B. `db/dashboard.duckdb`.
- Sie lesen die Gold-Parquet-Dateien direkt mit `read_parquet` und nicht über `db/mobilithek.duckdb`. Diese Datei
  wird nur lokal angelegt und enthält absolute Pfade.
- Weil die Views bei jeder Abfrage neu rechnen, sind sie nach jedem Gold-Lauf von selbst aktuell.
- Werden sie zu langsam (Prüfung mit `EXPLAIN ANALYZE`), werden sie nach jedem Gold-Lauf als Tabellen
  gespeichert. Das ist genauso aktuell, weil sich Gold nur bei diesem Lauf ändert.

### Langformat

Jeder Filter im Dashboard entspricht genau einer Spalte. Jede Kombination der Filterwerte ist in der View eine
eigene Zeile mit fertigem `wert`.

| Spalte | Bedeutung | in |
|---|---|---|
| `zeitraum` | `Tag`, `Aktuell` (nur A) oder `Gesamt (abgeschlossene Tage)` (nur B, C) | A, B, C |
| `datum` | Tag; leer bei `zeitraum` ≠ `Tag` | A, B, C |
| `ebene` | `Ladepunkt`, `Ladestation`, `Ladestandort` | A |
| `ladepunktart` | eine der sechs Ladepunktkategorien oder `Gesamt` | A, B, C, (D) |
| `status` | `frei`, `belegt`, `außer Betrieb`, `unbekannt` | B |
| `kennzahl` | was gezählt bzw. gemessen wird | A, B, C |
| `metrik` | `absolut` oder `anteilig` | A, B |
| `statistik` | `Summe` oder eine selbsterklärende Bezeichnung wie `Mittel je Ladepunkt und Tag` | A, B, C |
| `einheit` | Achsenbeschriftung, z. B. `Anzahl`, `kW`, `Stunden`, `h/24`, `Minuten`, `%` | A, B, C |
| `wert` | der Zahlenwert | A, B, C |
| `tag_abgeschlossen` | Tag liegt vollständig vor dem letzten Abruf | B, C |

Die Werte von `statistik` enthalten immer, worauf sich Mittel oder Median beziehen. So ist im Dashboard keine
Legende nötig.

### Ladepunktart

Es sind die Werte von `ladepunkt_kategorie` (Macro `etl/gold_dbt/macros/ladepunkt_kategorie.sql`, eingeteilt nach
`max_power_kw`), dazu `Gesamt`:

| ladepunktart | Regel |
|---|---|
| Normalladepunkt (bis 22 kW) | ≤ 22 kW |
| Schnellladepunkt (über 22 bis 149 kW) | > 22 und < 150 kW |
| HPC 150-299 kW | 150–299 kW |
| HPC 300-349 kW | 300–349 kW |
| HPC ab 350 kW | ≥ 350 kW |
| unbekannt | keine Leistungsangabe oder ≤ 0 |
| Gesamt | alle Ladepunkte |

- `Gesamt` wird in der View mitgerechnet, über `GROUPING SETS` und `coalesce(ladepunkt_kategorie, 'Gesamt')`.
- Das Dashboard summiert nie selbst über Kategorien, weil sich Mediane und Werte je Station nicht nachträglich
  zusammenfassen lassen.

### Tagesbestand

Ein Ladepunkt aus `dim_ladepunkt` gehört an Tag `d` zum Bestand, wenn beides gilt:

- `erstmals::date <= d`
- `entfernt` ist leer oder `entfernt::date > d`

Die Tage entstehen mit `generate_series(<erster Tag>, current_date, INTERVAL 1 DAY)`. Erster Tag ist der früheste
Wert von `erstmals`, heute der 27.11.2026. Diese Regel gilt für A und für die Ladepunkte ohne Statusdaten in B.

### Abgeschlossene Tage und Zeile „Gesamt“

- `tag_abgeschlossen` heißt: Der Tag liegt vollständig vor dem letzten Abruf (Stand). Der laufende Tag ist
  `false`. Seine Werte wachsen mit jedem Sync weiter.
- Die Zeilen mit `zeitraum = 'Gesamt (abgeschlossene Tage)'` fassen alle abgeschlossenen Tage zusammen.
- Mittel und Median über den ganzen Zeitraum werden **aus den einzelnen Zeilen** gerechnet (z. B. jede Kombination
  aus Ladepunkt und Tag), **nicht aus den Tageswerten**. Der Median der Tagesmediane ist nicht der Median über den
  Zeitraum, und das Mittel der Tagesmittel weicht ab, wenn der Bestand schwankt.

### Bekannte Einschränkungen

- Die Daten beginnen am 27.11.2026 (`erstmals`), die Tageswerte von `agg_tag_ladepunkt` am 29.11.2026.
- Leistung und Kategorie haben keine Historie. Vergangene Tage werden mit dem heutigen Stand aus `dim_ladepunkt`
  gerechnet.
- `station_id` und `site_id` sind nur innerhalb einer Quelle eindeutig. Gezählt wird deshalb nach
  `(quelle, station_id)` bzw. `(quelle, site_id)`, jeweils aus der Stammquelle in `dim_ladepunkt`.

---

## 2. A – Ladepunkte (`v_ladepunkt`)

**Quelle:** `dim_ladepunkt`, Tagesbestand nach Abschnitt 1.

**Zeiträume**

- `Tag`: Verlauf auf Tagesbasis seit Beginn.
- `Aktuell`: Bestand insgesamt, also der aktuelle Stand (`aktiv = true`). Er entspricht dem heutigen Tag im
  Verlauf.
- A braucht kein `tag_abgeschlossen`, weil der Bestand ein Stand ist und keine Summe über den Tag.

**Filter**

| Filter | Spalte | Werte |
|---|---|---|
| Kategorie | `ebene` | Ladepunkt, Ladestation, Ladestandort |
| Ladepunktart | `ladepunktart` | sechs Kategorien + Gesamt, **nur bei Ebene Ladepunkt**; Ladestation und Ladestandort nur `Gesamt` |
| Anzahl / Ladeleistung | `kennzahl` | `Anzahl`, `Ladeleistung` |
| Metrik | `metrik` | `absolut`, `anteilig` (nur bei Ebene Ladepunkt) |
| Mittel / Median | `statistik` | siehe Tabelle unten |

**Zeilen je Ebene**

| ebene | kennzahl | statistik | wert | einheit |
|---|---|---|---|---|
| Ladepunkt | Anzahl | Summe | Anzahl Ladepunkte | Anzahl |
| Ladepunkt | Ladeleistung | Summe | Summe `max_power_kw` | kW |
| Ladepunkt | Ladeleistung | Mittel je Ladepunkt / Median je Ladepunkt | `avg` / `median` von `max_power_kw` | kW |
| Ladestation | Anzahl | Summe | Anzahl Stationen mit mind. einem Ladepunkt im Bestand | Anzahl |
| Ladestation | Anzahl | Mittel je Ladestation / Median je Ladestation | Ladepunkte je Station | Anzahl |
| Ladestation | Ladeleistung | Summe | Summe kW aller Ladepunkte | kW |
| Ladestation | Ladeleistung | Mittel je Ladestation / Median je Ladestation | kW je Station | kW |
| Ladestandort | wie Ladestation, nur mit `site_id` und Bezeichnung `… je Ladestandort` | | | |

- **Anteilig**: nur bei Ebene Ladepunkt und `statistik = Summe`. Wert der Ladepunktart geteilt durch den Wert von
  `Gesamt` am selben Tag, Einheit `%`.
- Bei Ebene Ladestation oder Ladestandort gibt es keine Anteile, weil diese Ebenen nicht nach Ladepunktart
  aufgeteilt werden.
- Bei Ebene Ladepunkt gibt es kein Mittel und keinen Median der Anzahl, weil der Wert immer 1 wäre. Diese Zeilen
  entfallen.
- Ladepunktart `unbekannt` hat keine Leistung. Ihre Zeilen für die Ladeleistung bleiben leer. Im Anteil der Leistung
  zählt sie nicht mit.

---

## 3. B – Status (`v_status`)

**Quellen**

- `agg_tag_ladepunkt`, nur Zeilen mit `ist_statusquelle`.
- `fct_status_intervall` mit `letztes = true` für den Status am Tagesende, über `map_ladepunkt_zuordnung` auf
  `ist_statusquelle` gefiltert.
- Tagesbestand aus `dim_ladepunkt`, für Ladepunkte ohne Statusdaten.

**Statuswerte**

| status | enthält |
|---|---|
| frei | `frei_s` |
| belegt | `belegt_s` |
| außer Betrieb | `ausser_betrieb_s` |
| unbekannt | `unbekannt_s` + `luecke_s` + volle Tageszeit der Ladepunkte im Bestand ohne Statusdaten |

Damit ergibt jeder Ladepunkt im Bestand genau 24 h bzw. 100 %. Der laufende Tag hat statt 24 h die Zeit bis zum
Stand (`tag_s`). B bezieht sich auf denselben Bestand wie A.

**Zeiträume**

- `Tag`: Verlauf auf Tagesbasis seit Beginn, mit `tag_abgeschlossen`.
- `Gesamt (abgeschlossene Tage)`: Bestand insgesamt als Summe bzw. Durchschnitt über alle bisherigen abgeschlossenen
  Tage. Es ist **nicht** der aktuelle Stand.

**Filter**

| Filter | Spalte | Werte |
|---|---|---|
| Ladepunktart | `ladepunktart` | sechs Kategorien + Gesamt |
| Anzahl / Anteilig je Ladepunktart | `metrik` | `absolut`, `anteilig` (Anteil des Status an allen Status derselben Ladepunktart) |
| Mittel / Median | `statistik` | `Summe`, `Mittel je Ladepunkt und Tag`, `Median je Ladepunkt und Tag` |
| Stunden / h/24 | `einheit` | `Stunden`, `h/24` (Zeit geteilt durch `tag_s`) |

Zusätzlich gibt es die Spalte `kennzahl`:

- `Ladepunkte am Tagesende`: Anzahl der Ladepunkte je Status am Ende des Tages, Einheit `Anzahl`. Ladepunkte ohne
  Status am Tagesende zählen als `unbekannt`.
- `Zeit im Status`: Einheit `Stunden` oder `h/24`.

**Zeilen bei `zeitraum = Gesamt (abgeschlossene Tage)`**

| statistik | Ladepunkte am Tagesende | Zeit im Status |
|---|---|---|
| Summe | entfällt | Stunden je Status über alle Tage |
| Mittel / Median | Mittel / Median der Tageswerte (Bezeichnung `Mittel je Tag` / `Median je Tag`) | über alle Zeilen aus Ladepunkt und Tag |

---

## 4. C – Ladevorgänge (`v_ladevorgang`)

**Quellen**

- `fct_ladevorgang` mit `ist_statusquelle AND plausibel`. Der Tag eines Ladevorgangs ist der Tag seines Beginns
  (`datum`).
- `agg_tag_ladepunkt` mit `ist_statusquelle` für die Anzahl je Ladepunkt und Tag.

**Zeiträume**

- `Tag`: Verlauf auf Tagesbasis seit Beginn, mit `tag_abgeschlossen`.
- `Gesamt (abgeschlossene Tage)`: Bestand insgesamt als bisherige Summe bzw. bisheriger Durchschnitt.

**Filter**

| Filter | Spalte | Werte |
|---|---|---|
| Ladepunktart | `ladepunktart` | sechs Kategorien + Gesamt |
| Anzahl / Dauer | `kennzahl` | `Anzahl Ladevorgänge`, `Dauer Ladevorgänge` |
| Mittel / Median | `statistik` | siehe Tabelle unten |

| kennzahl | statistik | wert | einheit |
|---|---|---|---|
| Anzahl Ladevorgänge | Summe | Anzahl Ladevorgänge | Anzahl |
| Anzahl Ladevorgänge | Mittel je Ladepunkt und Tag / Median je Ladepunkt und Tag | aus `agg_tag_ladepunkt.n_ladevorgaenge` (Zeilen mit 0 zählen mit) | Anzahl |
| Dauer Ladevorgänge | Summe | Summe `dauer_min` | Minuten |
| Dauer Ladevorgänge | Mittel je Ladevorgang / Median je Ladevorgang | `avg` / `median` von `dauer_min` | Minuten |

- Ladepunkte ohne Statusdaten nehmen bei C nicht teil, anders als bei B. Ob dort geladen wurde, ist unbekannt. Als
  0 Ladevorgänge gezählt würden sie Mittel und Median verfälschen.
- Ein Ladevorgang über Mitternacht steht erst nach seinem Ende als plausibel in `fct_ladevorgang`. Der Wert eines
  gerade abgeschlossenen Tages kann sich deshalb beim nächsten Sync noch leicht erhöhen.

---

## 5. D – Aussagekraft der Daten (`v_datenqualitaet`)

**Spalten:** `bereich`, `kennzahl`, `zaehler`, `nenner`, `anteil_pct`. Jede Zeile ist eine KPI-Kachel im Dashboard.
Optional kommt `ladepunktart` (sechs Kategorien + Gesamt) für die Ladepunkt-Kennzahlen dazu.

| bereich | kennzahl | zaehler | nenner |
|---|---|---|---|
| Abos | Abos mit Daten | `dim_abo` mit `abostart` | alle `dim_abo` |
| Abos | Abos mit dyn-Abo | `dim_abo.dyn_abo` | alle `dim_abo` |
| Abos | Abos mit Statusdaten | Quellen, die bei mind. einem Ladepunkt `status_quelle` mit Status sind | alle `dim_abo` |
| Abos | Abos mit Preisen | Quellen in `fct_preis` | alle `dim_abo` |
| Ladepunkte | Ladepunkte mit Status | aktive mit `status_kategorie` | aktive Ladepunkte |
| Ladepunkte | Ladepunkte mit Preis | aktive mit Eintrag in `fct_preis` | aktive Ladepunkte |
| Ladepunkte | Ladepunkte mit Leistungsangabe | aktive mit Kategorie ≠ `unbekannt` | aktive Ladepunkte |
| Ladepunkte | Ladepunkte mit Bundesland | aktive mit `bundesland` | aktive Ladepunkte |
| Ladepunkte | Ladepunkte mit Statusmeldung in den letzten 24 h | aktive mit `status_seit` oder Statusabschnitt in den letzten 24 h | aktive Ladepunkte |
| Ladevorgänge | plausible Ladevorgänge | `fct_ladevorgang` mit `plausibel` | alle abgeschlossenen Ladevorgänge |
| Ladevorgänge | mittlere Abdeckung am letzten vollen Tag | Mittel `abdeckung_pct` | – |
| Aktualität | letzter Abruf | Zeitpunkt des Stands | – |

---

## 6. Prüfungen nach dem Anlegen

- **Doppelzählung:** Summe über die sechs Kategorien = `Gesamt`, bei Anzahl, Ladeleistung, Ladevorgängen und
  Stunden.
- **Anteile:** Bei A und B ergeben die Anteile zusammen 100 % je Tag und Ladepunktart.
- **Status:** Die Stunden je Ladepunkt und abgeschlossenem Tag ergeben 24 h.
- **Bestand:** Bei A ist die Anzahl Ladepunkte am heutigen Tag gleich der Anzahl der aktiven Ladepunkte in
  `dim_ladepunkt`.
- **Laufzeit:** jede View mit `EXPLAIN ANALYZE` prüfen, vor allem den Tagesbestand von A, der mit jedem Tag wächst.
