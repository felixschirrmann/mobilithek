-- Dashboard C – Karte: Ladevorgänge je Ladepunkt und Tag und Dauer je Ladevorgang je Gebiet (Deutschland, Bundesland,
-- Kreis) und Ladepunktart. Alle Ebenen fertig gerechnet, weil sich Mediane nicht zusammenfassen lassen. Alle Gebiete,
-- auch ohne Daten. bestand = Ø Ladepunkte mit Statusdaten je Tag (die Mindestgröße wendet die Seite an).
-- Ladepunkte ohne Region zählen nur in Deutschland.
WITH
arten(ladepunktart) AS (VALUES ('Gesamt'), ('NLP'), ('SLP'), ('HPC')),
gebiete AS (
    SELECT 'Deutschland' AS ebene, 'DE' AS id, 'Deutschland' AS name
    UNION ALL
    SELECT DISTINCT 'Bundesland', left(nuts_id, 3), bundesland FROM {{ ref('stg_nuts') }}
    UNION ALL
    SELECT 'Kreis', nuts_id, kreis FROM {{ ref('stg_nuts') }}
),
t AS (
    SELECT x.ebene, x.id, a.ladepunktart, t.n, t.datum
    FROM {{ ref('int_dash_ladetag') }} t
    JOIN arten a ON a.ladepunktart = 'Gesamt' OR a.ladepunktart = t.lpart,
    LATERAL (VALUES ('Deutschland', 'DE'), ('Bundesland', t.bundesland_id), ('Kreis', t.kreis_id)) AS x(ebene, id)
),
v AS (
    SELECT x.ebene, x.id, a.ladepunktart, v.dauer_min
    FROM {{ ref('int_dash_ladevorgang') }} v
    JOIN arten a ON a.ladepunktart = 'Gesamt' OR a.ladepunktart = v.lpart,
    LATERAL (VALUES ('Deutschland', 'DE'), ('Bundesland', v.bundesland_id), ('Kreis', v.kreis_id)) AS x(ebene, id)
),
tage AS (SELECT count(DISTINCT datum) AS n_tage FROM {{ ref('int_dash_ladetag') }}),
je_t AS (SELECT ebene, id, ladepunktart, sum(n) AS n, count(*) AS lp_tage FROM t GROUP BY ALL),
je_v AS (SELECT ebene, id, ladepunktart, median(dauer_min) AS dauer_median_min, avg(dauer_min) AS dauer_mittel_min
         FROM v GROUP BY ALL)
SELECT g.ebene, g.id, g.name, a.ladepunktart,
       coalesce(je_t.n, 0) AS n_ladevorgaenge, coalesce(je_t.lp_tage, 0) AS lp_tage,
       coalesce(je_t.lp_tage, 0) / tage.n_tage AS bestand,
       je_t.n / je_t.lp_tage AS je_lp_tag, je_v.dauer_median_min, je_v.dauer_mittel_min,
       {{ ladepunktart_sort('a.ladepunktart') }} AS ladepunktart_sort
FROM gebiete g
CROSS JOIN arten a
CROSS JOIN tage
LEFT JOIN je_t USING (ebene, id, ladepunktart)
LEFT JOIN je_v USING (ebene, id, ladepunktart)
