-- Dashboard A – Karte: Anzahl Ladepunkte und Ladeleistung je Kreis (NUTS 3), je Datenstand und Filter Ladepunktart
-- (Gesamt, NLP, SLP, HPC). Alle Kreise, auch ohne Ladepunkt (0). Nur absolute Werte.
-- Ladepunkte ohne Kreis (keine Koordinaten) fehlen hier, zählen aber in den KPIs.
WITH lp AS (SELECT * FROM {{ ref('int_dash_bestand') }}),
art AS (
    SELECT lp.*, 'Gesamt' AS filter_art FROM lp
    UNION ALL
    SELECT lp.*, lpart FROM lp WHERE lpart <> 'unbekannt'
),
je AS (
    SELECT datenstand, filter_art, kreis_id, count(*) AS n, coalesce(sum(kw), 0) AS kw
    FROM art WHERE kreis_id IS NOT NULL GROUP BY ALL
),
gitter AS (
    SELECT s.datenstand, f.filter_art, k.nuts_id AS kreis_id, k.kreis, k.bundesland
    FROM (SELECT DISTINCT datenstand FROM lp) s
    CROSS JOIN (VALUES ('Gesamt'), ('NLP'), ('SLP'), ('HPC')) f(filter_art)
    CROSS JOIN {{ ref('stg_nuts') }} k
)
SELECT
    g.datenstand, g.filter_art AS ladepunktart, g.kreis_id, g.kreis, g.bundesland, v.kennzahl, v.einheit, v.wert,
    {{ ladepunktart_sort('g.filter_art') }} AS ladepunktart_sort
FROM gitter g
LEFT JOIN je USING (datenstand, filter_art, kreis_id),
LATERAL (VALUES ('Anzahl', 'Anzahl', CAST(coalesce(je.n, 0) AS DOUBLE)),
                ('Ladeleistung', 'kW', coalesce(je.kw, 0))) AS v(kennzahl, einheit, wert)
