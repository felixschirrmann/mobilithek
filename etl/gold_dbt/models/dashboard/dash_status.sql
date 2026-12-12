-- Dashboard B – Status je Monat: Zeit je Statuskategorie als Mittel je Ladepunkt-Tag (dashboard/aufbau/specs_views.md,
-- Abschnitt 3). Ladepunkt-Tag: ein Ladepunkt an einem abgeschlossenen Tag, an dem er im Bestand ist (erstmals /
-- entfernt); Tage ab var dashboard_ab, laufender Monat bis gestern (laufend). Statuszeit aus agg_tag_ladepunkt der
-- Statusquelle; ohne Statusdaten zählt die ganze Zeit als unbekannt. unbekannt = Fenster − frei − belegt − außer Betrieb
-- (luecke_s steckt schon in den Kategorien). Basis int_dash_monat_lp (je Monat und Ladepunkt summiert, #43).
-- tageszeit (Europe/Berlin): '24 h', 'Tag (6–18 Uhr)', 'Nacht (18–6 Uhr)'; Nacht = 0–6 und 18–24 Uhr desselben
--   Kalendertags (ganzer Tag minus 6–18 Uhr; an Tagen mit Zeitumstellung 11 bzw. 13 h).
-- status 'in Betrieb' (KPI, nur 24 h): zeitgewichtete Ø Anzahl Ladepunkte je Tag mit Status frei oder belegt;
--   anteilig = Anteil am Ø Bestand. Die vier Status ergeben zusammen die Länge der Tageszeit und 100 %.
WITH lt AS (SELECT * FROM {{ ref('int_dash_status_monat') }}),
agg AS (
    SELECT monat, any_value(laufend) AS laufend, any_value(erster_tag) AS erster_tag,
           any_value(letzter_tag) AS letzter_tag, any_value(n_tage) AS n_tage, tageszeit,
           CASE WHEN grouping(lpart) = 1 THEN 'Gesamt' ELSE lpart END          AS ladepunktart,
           sum(n) AS n,
           sum(f) / sum(n) / 3600 AS frei_h,  sum(bl) / sum(n) / 3600 AS belegt_h,  sum(ab) / sum(n) / 3600 AS ausser_h,
           (sum(fenster) - sum(f) - sum(bl) - sum(ab)) / sum(n) / 3600 AS unbek_h,
           100 * sum(pf) / sum(n) AS frei_pct, 100 * sum(pbl) / sum(n) AS belegt_pct, 100 * sum(pab) / sum(n) AS ausser_pct,
           100 * (sum(n) - sum(pf) - sum(pbl) - sum(pab)) / sum(n) AS unbek_pct,
           sum(pf + pbl) AS ib
    FROM lt
    GROUP BY GROUPING SETS ((monat, tageszeit, lpart), (monat, tageszeit))
),
lang AS (
    SELECT a.monat, a.laufend, a.erster_tag, a.letzter_tag, a.tageszeit, a.ladepunktart, v.*
    FROM agg a,
    LATERAL (VALUES
        ('in Betrieb',    'absolut',  'Anzahl',  a.ib / a.n_tage),
        ('in Betrieb',    'anteilig', '%',       100 * a.ib / a.n),
        ('frei',          'absolut',  'Stunden', a.frei_h),
        ('frei',          'anteilig', '%',       a.frei_pct),
        ('belegt',        'absolut',  'Stunden', a.belegt_h),
        ('belegt',        'anteilig', '%',       a.belegt_pct),
        ('außer Betrieb', 'absolut',  'Stunden', a.ausser_h),
        ('außer Betrieb', 'anteilig', '%',       a.ausser_pct),
        ('unbekannt',     'absolut',  'Stunden', a.unbek_h),
        ('unbekannt',     'anteilig', '%',       a.unbek_pct)
    ) AS v(status, metrik, einheit, wert)
    WHERE v.status <> 'in Betrieb' OR a.tageszeit = '24 h'   -- in Betrieb hängt kaum von der Tageszeit ab
)
SELECT
    monat, laufend, tageszeit, ladepunktart, status, metrik, einheit, wert,
    {{ ladepunktart_sort('ladepunktart') }}                                             AS ladepunktart_sort,
    CASE tageszeit WHEN '24 h' THEN 0 WHEN 'Tag (6–18 Uhr)' THEN 1 WHEN 'Nacht (18–6 Uhr)' THEN 2 END AS tageszeit_sort,
    CASE status WHEN 'in Betrieb' THEN 0 WHEN 'frei' THEN 1 WHEN 'belegt' THEN 2
                WHEN 'außer Betrieb' THEN 3 WHEN 'unbekannt' THEN 4 END                 AS status_sort,
    erster_tag, letzter_tag,
    timezone('{{ var("tz") }}', {{ stand() }})                                          AS stand   -- Ortszeit
FROM lang
