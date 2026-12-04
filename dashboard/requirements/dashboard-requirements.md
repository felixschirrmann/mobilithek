# Dashboard-Werkzeuge: Vergleich

Stand: 04.12.2026

Vergleich der bisher betrachteten Werkzeuge für das Dashboard auf den Views aus
`dashboard/aufbau/spezifikation_views.md`. Die Bewertungen beziehen sich auf diesen Anwendungsfall.

**Anforderungen**

- Die Daten liegen als DuckDB/Parquet auf einer Oracle-VM (ARM, Ubuntu, Always Free).
- Das Dashboard soll sich automatisch aktualisieren, sobald neue Daten vorliegen.
- Es soll öffentlich über einen Link erreichbar sein.
- Es soll möglichst kostenlos sein.
- Es soll per Agent bearbeitbar sein, als Dashboard als Code.

**Betrachtete Werkzeuge**

| Werkzeug | Art | Betrieb |
|---|---|---|
| Tableau Public | Desktop-Programm + öffentliche Plattform | gehostet von Tableau |
| Power BI | Desktop-Programm + Cloud-Dienst | gehostet von Microsoft |
| Looker Studio (+ BigQuery) | Web-Werkzeug von Google | gehostet von Google |
| Metabase | BI-Server (Open Source) | selbst auf der VM |
| Grafana | Dashboard-Server (Open Source) | selbst auf der VM |
| Apache Superset | BI-Server (Open Source) | selbst auf der VM |
| Evidence (Open Source) | statische Seite aus Markdown + SQL | Bau auf der VM, Hosting statisch |
| Evidence Studio | Nachfolger von Evidence als gehosteter Dienst | gehostet von Evidence |
| Streamlit | Python-Framework für Daten-Apps | selbst auf der VM oder Community Cloud |

**Kennzeichnung**

- **getestet**: im Projekt ausprobiert.
- **ungeprüft**: Herstellerangabe oder Kenntnisstand, nicht selbst überprüft.
- Bewertung: ●●● gut · ●● mittel · ● schwach · – nicht möglich.
- Sortierung: Die Tabellen der Kapitel 1–4 sind absteigend nach Bewertung sortiert. Die Übersicht in Kapitel 5
  ist absteigend nach der Summe der Punkte aus Design, Daten, Code und Link sortiert (– und ? zählen 0). Bei
  Gleichstand bleibt die ursprüngliche Reihenfolge.

---

## 1. Design-Flexibilität: Wie viel lässt sich ändern?

| Werkzeug | Bewertung | Möglichkeiten | Grenzen |
|---|---|---|---|
| Tableau Public | ●●● | Layout pixelgenau, sehr viele Diagrammtypen, berechnete Felder, Aktionen zwischen Diagrammen | Gestaltung nur im Desktop-Programm |
| Power BI | ●●● | Layout frei, große Auswahl an Visuals (auch eigene), Themes, DAX-Berechnungen | – |
| Superset | ●●● | sehr viele Diagrammtypen (ECharts), CSS je Dashboard, abhängige Filter | Diagramme bauen auf Aggregaten auf, aufwendige Bedienung |
| Evidence (Open Source) | ●●● | Raster (`Grid`), Tabs, Kennzahl-Kacheln mit Mini-Verlauf, eigene Layouts, Tailwind-CSS, eigene Svelte-Komponenten, beliebige ECharts-Diagramme. **getestet:** Dashboard-Layout ohne Menü, Schaltflächen als Filter, Ringdiagramm über ECharts | kein Ziehen und Ablegen, Anordnung nur im Code. Von Haus aus eher Bericht als Dashboard |
| Streamlit | ●●● | alles, was Python und Plotly bzw. Altair hergeben | alles selbst programmieren |
| Looker Studio | ●● | Ziehen und Ablegen, Themes, gängige Diagrammtypen | wenig Spielraum bei Details, Community-Visualisierungen nur eingeschränkt |
| Grafana | ●● | Raster aus Panels mit Ziehen und Ablegen, viele Panel-Typen (Zeitreihe, Stat, Balken, Kreis/Ring, Tabelle), Plugins, verkettete Filter-Variablen | stark bei Zeitreihen und Kennzahlen, schwächer bei klassischen Business-Diagrammen. **getestet:** Kacheln, Balken und Zeitreihe |
| Evidence Studio | ●● (ungeprüft) | Komponenten in neuer Syntax (`{% … /%}`), ähnlicher Umfang wie die Open-Source-Version | wie weit eigene Komponenten und eigenes CSS möglich sind, ist ungeprüft |
| Metabase | ● | Raster aus Kacheln, Standarddiagramme, einfache Filter | kaum Gestaltung, eigene Farben und Branding nur in der kostenpflichtigen Version |

---

## 2. Datenanbindung und Datenaktualisierung

| Werkzeug | Bewertung | Anbindung an DuckDB/Parquet auf der VM | Aktualisierung |
|---|---|---|---|
| Grafana | ●●● **getestet** | Plugin `motherduck-duckdb-datasource` 0.4.6 (DuckDB 1.5.6) läuft auf der VM (ARM). Die Datei muss im Speicherformat `v1.0.0` vorliegen. Das Plugin hält die Datei nicht offen | **sofort:** Ersetzt der Export die Datei, liefert schon die nächste Abfrage die neuen Daten. Abfragen 30–50 ms. Automatische Aktualisierung im Intervall |
| Streamlit | ●●● (ungeprüft) | Python liest DuckDB/Parquet direkt | live bei jedem Aufruf |
| Looker Studio | ●● (ungeprüft) | Die VM lädt nach jedem Lauf die Parquet-Dateien nach **BigQuery** (Gratiskontingent 10 GB, Abrechnungskonto nötig) | Abfragen live, Cache einstellbar ab 15 Minuten |
| Metabase | ●● **getestet** | DuckDB-Treiber von MotherDuck (1.5.6.0) läuft auf der VM (ARM). Die Verbindung ist auf Wunsch nur lesend (`read_only`), dann können andere Prozesse (z. B. Grafana) parallel lesen. Benötigt eine Java-Laufzeit und etwa 1,5 GB RAM | live bei jedem Aufruf, automatische Aktualisierung des Dashboards im Intervall. Das Verhalten beim Ersetzen der Datei durch den Export ist noch nicht getestet |
| Superset | ●● (ungeprüft) | SQLAlchemy-Treiber `duckdb-engine` | live, mit Cache, automatische Aktualisierung im Intervall |
| Evidence (Open Source) | ●● **getestet** | DuckDB-Connector liest `db/dashboard.duckdb` beim Bau. Die Daten werden als Parquet in die Seite gepackt und im Browser mit DuckDB-WASM gefiltert | **nur mit Neubau:** Export → `evidence sources` → `evidence build` → Seite hochladen. Danach statisch bis zum nächsten Bau |
| Tableau Public | ● | keine direkte Anbindung. Umweg: Die VM schreibt die Views nach jedem Lauf in ein **Google Sheet** (Dienstkonto, Sheets-API). Grenze: 10 Mio. Zellen je Sheet | automatisch nur bei Google Sheets, **höchstens einmal täglich** zu einer Zeit, die Tableau festlegt. OData, CSV u. a. nur von Hand |
| Power BI | ● (ungeprüft) | DuckDB über ODBC. Für geplante Aktualisierung aus der VM ist ein **On-Premises-Gateway** nötig, das nur unter **Windows** läuft. Die VM ist Linux/ARM | geplant (Pro: bis 8-mal täglich) |
| Evidence Studio | ● (ungeprüft) | gehostet, erreicht die VM nicht direkt. Parquet-Dateien hochladen (nur von Hand) oder per **Bucket-Connector** aus S3-Speicher lesen, z. B. Oracle Object Storage; die S3-Kompatibilität ist ungeprüft | Bucket-Connector liest ohne Sync, im kostenlosen Tarif laut Angaben tägliche Aktualisierung. Wie beides zusammenspielt, ist ungeprüft |

**Gemeinsamer Baustein:** Für alle Werkzeuge rechnet ein Exportschritt nach jedem Gold-Lauf die Views fertig
(`dashboard/export_views.py` → `db/dashboard.duckdb`). Das Werkzeug muss dann nur noch fertige Zeilen lesen und
filtern.

---

## 3. Dashboard als Code / bearbeitbar durch Agents

| Werkzeug | Bewertung | Format | Bearbeitung durch Agents |
|---|---|---|---|
| Power BI | ●●● | PBIP-Projekt mit TMDL (Modell) und JSON (Berichte) | gut. Mit skills-for-fabric gibt es fertige Anleitungen für Agents |
| Grafana | ●●● **getestet** | Dashboard als JSON-Datei, Datenquelle als YAML, beides beim Start eingelesen (Provisioning) | gut. Die Dateien liegen im Repo, Änderungen werden ohne Neustart übernommen. **Bei Tests aufgefallen:** Bei diesem Plugin muss `format` eine Zahl sein (`1` = Tabelle), und Variablen in SQL schreibt man als `${variable:sqlstring}` |
| Evidence (Open Source) | ●●● **getestet** | Markdown-Seiten mit SQL-Blöcken und Komponenten, Layout als Svelte | sehr gut. Jede Seite ist eine Textdatei, Diagramme, Filter und Layout lassen sich vollständig im Code anlegen |
| Evidence Studio | ●●● (ungeprüft) | Markdown in neuer Syntax, CLI mit `evidence validate` und `evidence docs` | ausdrücklich für Agents ausgelegt: Die Vorlage bringt eine `AGENTS.md` mit. Die Anmeldung erfolgt durch den Nutzer im Browser |
| Streamlit | ●●● | Python-Code | sehr gut, aber alles ist Programmcode |
| Superset | ●● | Export und Import als YAML-ZIP (auch in der kostenlosen Version) | möglich, aber verschachteltes Layout-JSON |
| Metabase | ●● **getestet** | interne Datenbank. Export und Import als YAML nur in den kostenpflichtigen Versionen | über die REST-API gut machbar: Das ganze Dashboard (Admin-Konto, Datenbank, Fragen mit SQL und Filter-Variablen, Kacheln, Ring, Verlauf, Filter) entsteht per Skript (`dashboard/metabase/aufbau_metabase.py`), das im Repo liegt. Ein erneuter Lauf baut es neu auf. Änderungen in der Oberfläche fließen nicht ins Skript zurück; die API-Felder sind wenig dokumentiert |
| Tableau Public | ● | `.twb` (XML, nicht dokumentiert), `.twbx` (ZIP mit Daten) | kleine Änderungen möglich (Felder, Filter, Farben, Datenquelle). Neu aufbauen ist fehleranfällig. Die Tableau Document API ändert nur Verbindungen und Felder |
| Looker Studio | – | kein Dateiformat. Die API verwaltet nur Berechtigungen und Assets | praktisch nicht möglich |

---

## 4. Public Dashboard Link

| Werkzeug | Bewertung | Öffentlicher Zugang | Hinweise |
|---|---|---|---|
| Tableau Public | ●●● | immer öffentlich auf public.tableau.com | alle Daten im Dashboard sind öffentlich und herunterladbar. Privat geht nicht |
| Looker Studio | ●●● (ungeprüft) | Freigabe „Jeder mit dem Link“ | Abfragen laufen mit den Zugangsdaten des Eigentümers, BigQuery-Kosten fallen beim Eigentümer an |
| Metabase | ●●● (ungeprüft) | öffentlicher Link bzw. Einbettung je Dashboard, Filter nutzbar | erfordert offenen Port, Domain und HTTPS auf der VM |
| Evidence (Open Source) | ●●● | statische Seite auf beliebigem Hosting (z. B. GitHub Pages, Cloudflare Pages) | ohne offenen Port auf der VM. Die eingebetteten Daten (Parquet) sind öffentlich abrufbar |
| Power BI | ●● (ungeprüft) | „Im Web veröffentlichen“ erzeugt einen öffentlichen Link | braucht eine Pro-Lizenz und die Freigabe in den Admin-Einstellungen |
| Grafana | ●● | anonymer Zugang mit Leserechten (mit Filtern) oder „extern geteilte Dashboards“ | extern geteilte Dashboards unterstützen nach Kenntnisstand keine Filter-Variablen (ungeprüft). Erfordert offenen Port, Domain und HTTPS. **getestet:** nur über SSH-Tunnel |
| Streamlit | ●● (ungeprüft) | Community Cloud (öffentlich, aus GitHub-Repo) oder selbst betrieben | Community Cloud erreicht die VM nicht. Selbst betrieben erfordert es offenen Port, Domain und HTTPS |
| Superset | ● (ungeprüft) | Rolle „Public“ mit Leserechten konfigurieren | umständlich, erfordert offenen Port, Domain und HTTPS |
| Evidence Studio | ? (ungeprüft) | Freigaben über `access.yaml` mit eingetragenen Lesern | ob es im kostenlosen Tarif einen öffentlichen Link ohne Anmeldung gibt, ist ungeprüft |

---

## 5. Übersicht

| Werkzeug | Design | Daten und Aktualität | als Code / Agents | Public Link | Kosten | Wartung |
|---|---|---|---|---|---|---|
| Evidence (Open Source) | ●●● | ●● (nur mit Neubau) **getestet** | ●●● **getestet** | ●●● | 0 € | **wird seit 02/2026 nicht mehr weiterentwickelt** |
| Streamlit | ●●● | ●●● | ●●● | ●● | 0 € | Server, alles selbst programmiert |
| Grafana | ●● | ●●● **getestet** | ●●● **getestet** | ●● | 0 € | Server, Updates, Sicherheit |
| Power BI | ●●● | ● (Gateway nur Windows) | ●●● | ●● | Pro-Lizenz | keine |
| Tableau Public | ●●● | ● (max. täglich, über Sheets) | ● | ●●● | 0 € | keine |
| Superset | ●●● | ●● | ●● | ● | 0 € | hoch (mehrere Dienste, 2–4 GB RAM) |
| Metabase | ● | ●● **getestet** | ●● **getestet** | ●●● | 0 € | Server, Updates, Sicherheit; Java, etwa 1,5 GB RAM |
| Looker Studio | ●● | ●● (über BigQuery) | – | ●●● | 0 € im Gratiskontingent | keine |
| Evidence Studio | ●● | ● (ungeprüft) | ●●● | ? | Hobby kostenlos, sonst offen | keine (gehostet) |

**Stand der Bewertung**

- **Grafana** erfüllt die Anforderungen an Aktualität und Dashboard als Code nachweislich (getestet). Für den
  öffentlichen Zugang fehlen offener Port, Domain und HTTPS. Offen ist, ob Filter im öffentlichen Modus nutzbar
  sind.
- **Evidence (Open Source)** bietet die größte Gestaltungsfreiheit bei voller Bearbeitbarkeit als Code und braucht
  keinen offenen Port. Die Daten sind dort aber nur so aktuell wie der letzte Bau, und das Projekt wird nicht mehr
  weiterentwickelt.
- **Tableau Public** und **Looker Studio** sind ohne eigenen Server öffentlich. Tableau Public aktualisiert höchstens
  täglich, und beide sind kaum als Code bearbeitbar.
