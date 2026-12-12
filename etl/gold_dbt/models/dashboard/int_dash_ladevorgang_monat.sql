-- Dashboard C – Basis Dauer: je Monat, Gebiet bzw. Betreiber und Ladepunktart Anzahl, Median und Mittel der Dauer
-- plausibler Ladevorgänge (Beginn an einem abgeschlossenen Tag ab var('dashboard_ab'), laufender Monat bis gestern)
-- und die Verteilung nach Dauerklassen (d1..d9: unter 15 min, 15–30 min, 30–60 min, 1–2 h, 2–4 h, 4–8 h, 8–12 h,
-- 12–24 h, über 24 h). Mediane lassen sich nicht zusammenfassen, deshalb alle Gruppen fertig gerechnet.
-- ebene: 'Deutschland' (id 'DE'), 'Bundesland', 'Kreis' (NUTS-ID, ohne Region keine Zeile), 'Betreiber' (id = Name).
-- ladepunktart: 'Gesamt' (auch ohne Leistungsangabe) und NLP, SLP, HPC, unbekannt.
-- Inkrementell wie int_dash_monat_lp: abgeschlossene Monate einmal gerechnet, Region und Betreiber mit dem Stand bei
-- ihrer letzten Rechnung (#43). Kein Export.
{{ config(materialized='incremental', incremental_strategy='append', pre_hook="{{ dash_monate_loeschen() }}") }}
WITH
monate AS (SELECT * FROM ({{ dash_monate() }}) WHERE {{ dash_monate_neu() }}),
v AS (
    SELECT m.monat, l.dauer_min, {{ ladepunktart('d.max_power_kw') }} AS lpart,
           d.bundesland_id, d.kreis_id, coalesce(d.betreiber_name, 'ohne Angabe') AS betreiber
    FROM {{ ref('fct_ladevorgang') }} l
    JOIN monate m ON l.datum BETWEEN m.m0 AND m.m1
    JOIN {{ ref('dim_ladepunkt') }} d USING (master_id)
    WHERE l.ist_statusquelle AND l.plausibel
),
e AS (
    SELECT v.monat, x.ebene, x.id, v.lpart, v.dauer_min
    FROM v,
    LATERAL (VALUES ('Deutschland', 'DE'), ('Bundesland', v.bundesland_id), ('Kreis', v.kreis_id),
                    ('Betreiber', v.betreiber)) AS x(ebene, id)
    WHERE x.id IS NOT NULL
),
agg AS (
    SELECT monat, ebene, id, CASE WHEN grouping(lpart) = 1 THEN 'Gesamt' ELSE lpart END AS ladepunktart,
           count(*) AS n_lv, median(dauer_min) AS dauer_median_min, avg(dauer_min) AS dauer_mittel_min,
           count(*) FILTER (WHERE dauer_min < 15) AS d1,
           count(*) FILTER (WHERE dauer_min >= 15 AND dauer_min < 30) AS d2,
           count(*) FILTER (WHERE dauer_min >= 30 AND dauer_min < 60) AS d3,
           count(*) FILTER (WHERE dauer_min >= 60 AND dauer_min < 120) AS d4,
           count(*) FILTER (WHERE dauer_min >= 120 AND dauer_min < 240) AS d5,
           count(*) FILTER (WHERE dauer_min >= 240 AND dauer_min < 480) AS d6,
           count(*) FILTER (WHERE dauer_min >= 480 AND dauer_min < 720) AS d7,
           count(*) FILTER (WHERE dauer_min >= 720 AND dauer_min < 1440) AS d8,
           count(*) FILTER (WHERE dauer_min >= 1440) AS d9
    FROM e
    GROUP BY GROUPING SETS ((monat, ebene, id, lpart), (monat, ebene, id))
)
SELECT agg.*, m.laufend
FROM agg JOIN monate m USING (monat)
