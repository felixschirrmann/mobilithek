-- Dashboard B – Status je Monat, Bundesland und Kreis (Karte): gleiche Kennzahlen wie dash_status.
-- Region ohne Historie (heutiger Wert); Ladepunkte ohne Region stehen unter 'ohne Angabe' ('Kreis': je Bundesland eine
-- Zeile, da manche nur das Bundesland melden).
-- bestand = Ø Anzahl Ladepunkte je Tag (Gewicht beim Zusammenfassen, Mindestgröße). 'in Betrieb' absolut teilt durch
-- alle Tage des Monats, damit die Summe über eine Gruppe den Gesamtwert ergibt.
-- Gruppe Betreiber am 12.12.2026 entfernt (Seite zeigt keine Betreibernamen mehr, #43).
WITH lt AS (SELECT * FROM {{ ref('int_dash_status_monat') }}),
g AS (
    SELECT 'Bundesland' AS gruppe, bundesland_id AS id, bundesland AS name, bundesland,
           lt.* EXCLUDE (bundesland_id, bundesland, kreis_id, kreis) FROM lt
    UNION ALL
    SELECT 'Kreis', kreis_id, kreis, bundesland, lt.* EXCLUDE (bundesland_id, bundesland, kreis_id, kreis) FROM lt
),
agg AS (
    SELECT monat, any_value(laufend) AS laufend, any_value(erster_tag) AS erster_tag,
           any_value(letzter_tag) AS letzter_tag, any_value(n_tage) AS n_tage,
           gruppe, id, name, bundesland, tageszeit,
           CASE WHEN grouping(lpart) = 1 THEN 'Gesamt' ELSE lpart END AS ladepunktart,
           sum(n) AS n,
           sum(f) / sum(n) / 3600 AS frei_h,  sum(bl) / sum(n) / 3600 AS belegt_h,
           sum(ab) / sum(n) / 3600 AS ausser_h, (sum(fenster) - sum(f) - sum(bl) - sum(ab)) / sum(n) / 3600 AS unbek_h,
           100 * sum(pf) / sum(n) AS frei_pct, 100 * sum(pbl) / sum(n) AS belegt_pct,
           100 * sum(pab) / sum(n) AS ausser_pct, 100 * (sum(n) - sum(pf) - sum(pbl) - sum(pab)) / sum(n) AS unbek_pct,
           sum(pf + pbl) AS ib
    FROM g
    GROUP BY GROUPING SETS ((monat, gruppe, id, name, bundesland, tageszeit, lpart),
                            (monat, gruppe, id, name, bundesland, tageszeit))
),
lang AS (
    SELECT a.monat, a.laufend, a.erster_tag, a.letzter_tag, a.gruppe, a.id, a.name, a.bundesland, a.tageszeit,
           a.ladepunktart, a.n / a.n_tage AS bestand, v.*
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
    WHERE v.status <> 'in Betrieb' OR a.tageszeit = '24 h'
)
SELECT
    monat, laufend, gruppe, id, name, bundesland, tageszeit, ladepunktart, status, metrik, einheit, wert, bestand,
    {{ ladepunktart_sort('ladepunktart') }}                                             AS ladepunktart_sort,
    CASE tageszeit WHEN '24 h' THEN 0 WHEN 'Tag (6–18 Uhr)' THEN 1 WHEN 'Nacht (18–6 Uhr)' THEN 2 END AS tageszeit_sort,
    CASE status WHEN 'in Betrieb' THEN 0 WHEN 'frei' THEN 1 WHEN 'belegt' THEN 2
                WHEN 'außer Betrieb' THEN 3 WHEN 'unbekannt' THEN 4 END                 AS status_sort,
    erster_tag, letzter_tag,
    timezone('{{ var("tz") }}', {{ stand() }})                                          AS stand   -- Ortszeit
FROM lang
