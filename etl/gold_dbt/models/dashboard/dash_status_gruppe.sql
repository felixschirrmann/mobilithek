-- Dashboard B – Status je Bundesland, Kreis und Betreiber: gleiche Kennzahlen wie dash_status, nur Zeitraum Gesamt
-- (alle abgeschlossenen Tage ab dashboard_ab).
-- gruppe 'Betreiber': einzeln die Top 10 nach Anzahl Ladepunkte und die Top 10 nach Ladeleistung (dash_ladepunkt_rang,
--   Datenstand aktuell, Ladepunktart Gesamt; Spalten rang_anzahl, rang_leistung), alle anderen als 'übrige Betreiber'.
-- Region und Betreiber ohne Historie (heutiger Wert); Ladepunkte ohne Region stehen unter 'ohne Angabe' ('Kreis': je Bundesland eine Zeile, da manche nur das Bundesland melden).
-- bestand = Ø Anzahl Ladepunkte je Tag (Gewicht beim Zusammenfassen, Mindestgröße). 'in Betrieb' absolut teilt durch
-- alle Tage des Zeitraums, damit die Summe über eine Gruppe den Gesamtwert ergibt.
WITH lt AS (SELECT * FROM {{ ref('int_dash_status_lt') }}),
top AS (
    SELECT name AS betreiber,
           min(rang) FILTER (WHERE kennzahl = 'Anzahl')       AS rang_anzahl,
           min(rang) FILTER (WHERE kennzahl = 'Ladeleistung') AS rang_leistung
    FROM {{ ref('dash_ladepunkt_rang') }}
    WHERE datenstand = 'aktuell' AND ladepunktart = 'Gesamt' AND gruppe = 'Betreiber' AND metrik = 'absolut'
      AND rang <= 10
    GROUP BY name
),
-- Voraggregation: je Tageszeit, Ladepunktart, Region und Betreiber(-rest)
vor AS (
    SELECT tageszeit, lpart, bundesland_id, bundesland, kreis_id, kreis,
           CASE WHEN top.betreiber IS NULL THEN 'übrige Betreiber' ELSE lt.betreiber END AS betreiber,
           count(*) AS n, sum(f) AS f, sum(bl) AS bl, sum(ab) AS ab, sum(fenster - f - bl - ab) AS unbek,
           sum(f / fenster) AS pf, sum(bl / fenster) AS pbl, sum(ab / fenster) AS pab,
           sum((fenster - f - bl - ab) / fenster) AS punbek, sum((f + bl) / fenster) AS ib
    FROM lt LEFT JOIN top ON top.betreiber = lt.betreiber
    GROUP BY ALL
),
g AS (
    SELECT 'Bundesland' AS gruppe, bundesland_id AS id, bundesland AS name, bundesland, vor.* EXCLUDE (bundesland_id, bundesland, kreis_id, kreis, betreiber) FROM vor
    UNION ALL
    SELECT 'Kreis', kreis_id, kreis, bundesland, vor.* EXCLUDE (bundesland_id, bundesland, kreis_id, kreis, betreiber) FROM vor
    UNION ALL
    SELECT 'Betreiber', NULL, betreiber, NULL, vor.* EXCLUDE (bundesland_id, bundesland, kreis_id, kreis, betreiber) FROM vor
),
tage AS (SELECT count(DISTINCT datum) AS n_tage, min(datum) AS erster_tag, max(datum) AS letzter_tag FROM lt),
agg AS (
    SELECT gruppe, id, name, bundesland, tageszeit,
           CASE WHEN grouping(lpart) = 1 THEN 'Gesamt' ELSE lpart END AS ladepunktart,
           sum(n) AS n,
           sum(f) / sum(n) / 3600 AS frei_h,  sum(bl) / sum(n) / 3600 AS belegt_h,
           sum(ab) / sum(n) / 3600 AS ausser_h, sum(unbek) / sum(n) / 3600 AS unbek_h,
           100 * sum(pf) / sum(n) AS frei_pct, 100 * sum(pbl) / sum(n) AS belegt_pct,
           100 * sum(pab) / sum(n) AS ausser_pct, 100 * sum(punbek) / sum(n) AS unbek_pct,
           sum(ib) AS ib
    FROM g
    GROUP BY GROUPING SETS ((gruppe, id, name, bundesland, tageszeit, lpart),
                            (gruppe, id, name, bundesland, tageszeit))
),
lang AS (
    SELECT a.gruppe, a.id, a.name, a.bundesland, a.tageszeit, a.ladepunktart,
           a.n / t.n_tage AS bestand, t.erster_tag, t.letzter_tag, v.*
    FROM agg a CROSS JOIN tage t,
    LATERAL (VALUES
        ('in Betrieb',    'absolut',  'Anzahl',  a.ib / t.n_tage),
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
    l.gruppe, l.id, l.name, l.bundesland, top.rang_anzahl, top.rang_leistung, l.tageszeit, l.ladepunktart,
    l.status, l.metrik, l.einheit, l.wert, l.bestand,
    {{ ladepunktart_sort('l.ladepunktart') }}                                           AS ladepunktart_sort,
    CASE l.tageszeit WHEN '24 h' THEN 0 WHEN 'Tag (6–18 Uhr)' THEN 1 WHEN 'Nacht (18–6 Uhr)' THEN 2 END AS tageszeit_sort,
    CASE l.status WHEN 'in Betrieb' THEN 0 WHEN 'frei' THEN 1 WHEN 'belegt' THEN 2
                  WHEN 'außer Betrieb' THEN 3 WHEN 'unbekannt' THEN 4 END               AS status_sort,
    l.erster_tag, l.letzter_tag,
    timezone('{{ var("tz") }}', {{ stand() }})                                          AS stand   -- Ortszeit
FROM lang l
LEFT JOIN top ON l.gruppe = 'Betreiber' AND top.betreiber = l.name
