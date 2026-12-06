-- Dashboard A – Top 10 Betreiber und Datenanbieter nach Anzahl Ladepunkte bzw. Ladeleistung, je Datenstand und
-- Filter Ladepunktart (Gesamt, NLP, SLP, HPC).
-- gruppe 'Betreiber' / 'Datenanbieter': anteilig = Anteil an allen Ladepunkten bzw. der gesamten Ladeleistung (der Art).
-- gruppe 'Betreiber je Datenanbieter': Top 10 Betreiber innerhalb eines Datenanbieters (Spalte datenanbieter);
--   anteilig = Anteil an den Ladepunkten bzw. der Ladeleistung dieses Datenanbieters.
-- Datenanbieter = Stammquelle des Ladepunkts: jeder Ladepunkt zählt bei genau einem Datenanbieter.
WITH lp AS (SELECT * FROM {{ ref('int_dash_bestand') }}),
art AS (
    SELECT lp.*, 'Gesamt' AS filter_art FROM lp
    UNION ALL
    SELECT lp.*, lpart FROM lp WHERE lpart <> 'unbekannt'
),
je AS (
    SELECT datenstand, filter_art, 'Betreiber' AS gruppe, CAST(NULL AS VARCHAR) AS datenanbieter, betreiber AS name,
           count(*) AS n, coalesce(sum(kw), 0) AS kw
    FROM art GROUP BY ALL
    UNION ALL
    SELECT datenstand, filter_art, 'Datenanbieter', NULL, datenanbieter, count(*), coalesce(sum(kw), 0)
    FROM art GROUP BY ALL
    UNION ALL
    SELECT datenstand, filter_art, 'Betreiber je Datenanbieter', datenanbieter, betreiber, count(*), coalesce(sum(kw), 0)
    FROM art GROUP BY ALL
),
lang AS (
    SELECT je.datenstand, je.filter_art, je.gruppe, je.datenanbieter, je.name, v.kennzahl, v.wert,
           sum(v.wert) OVER (PARTITION BY je.datenstand, je.filter_art, je.gruppe, je.datenanbieter, v.kennzahl) AS ganzes
    FROM je,
    LATERAL (VALUES ('Anzahl', CAST(je.n AS DOUBLE)), ('Ladeleistung', je.kw)) AS v(kennzahl, wert)
),
rang AS (
    SELECT *, row_number() OVER (PARTITION BY datenstand, filter_art, gruppe, datenanbieter, kennzahl
                                 ORDER BY wert DESC, name) AS rang
    FROM lang
    WHERE wert > 0
)
SELECT
    r.datenstand, r.filter_art AS ladepunktart, r.gruppe, r.datenanbieter, r.name, r.rang, r.kennzahl, v.metrik,
    v.einheit, v.wert,
    {{ ladepunktart_sort('r.filter_art') }} AS ladepunktart_sort
FROM rang r,
LATERAL (VALUES ('absolut',  CASE r.kennzahl WHEN 'Anzahl' THEN 'Anzahl' ELSE 'kW' END, r.wert),
                ('anteilig', '%', 100.0 * r.wert / r.ganzes)) AS v(metrik, einheit, wert)
WHERE r.rang <= 10
