-- je Betreibername: Herkunft des Namens, Ladepunkte (gemeldet/gesamt), Betreiber-IDs, Quellen, gemeldete Namensvarianten
WITH lp AS (SELECT * FROM {{ ref('int_lp') }}),
     z AS (SELECT * FROM {{ ref('int_zuordnung') }}),
     master AS (SELECT * FROM {{ ref('int_master') }}),
     v AS (SELECT lp.betreiber_name, lp.name_roh, count(*) n FROM lp JOIN z USING (betreiber, point_id)
           WHERE z.ist_stammquelle AND lp.gemeldet AND lp.name_roh IS NOT NULL GROUP BY ALL),
     vv AS (SELECT betreiber_name, count(*) namen_varianten,
                   string_agg(name_roh, ' | ' ORDER BY rn) FILTER (WHERE rn <= 5) namen_beispiele
            FROM (SELECT *, row_number() OVER (PARTITION BY betreiber_name ORDER BY n DESC, name_roh) rn FROM v)
            GROUP BY 1),
     g AS (SELECT betreiber_name, string_agg(DISTINCT betreiber_name_quelle, ',' ORDER BY betreiber_name_quelle) betreiber_name_quelle,
                  count(*) FILTER (WHERE gemeldet) ladepunkte_gemeldet, count(*) ladepunkte,
                  string_agg(DISTINCT betreiber_id, ',' ORDER BY betreiber_id) betreiber_ids,
                  string_agg(DISTINCT betreiber, ',' ORDER BY betreiber) quellen
           FROM master GROUP BY 1)
SELECT g.*, coalesce(vv.namen_varianten, 0) AS namen_varianten, vv.namen_beispiele
FROM g LEFT JOIN vv USING (betreiber_name)
