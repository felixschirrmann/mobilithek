-- Abos: Abostart = erster Abruf mit Daten (HTTP 200), mindestens so früh wie im letzten Gold-Stand
WITH neu AS (SELECT regexp_replace(name, '_dyn$', '') AS betreiber, min(ts_utc) AS abostart
             FROM {{ ref('stg_polls') }} WHERE http = 200 GROUP BY 1),
     alle AS (SELECT betreiber, min(abostart) AS abostart
              FROM (SELECT * FROM neu UNION ALL SELECT betreiber, abostart FROM {{ ref('stg_abo_vorher') }})
              GROUP BY 1)
SELECT c.betreiber, a.abostart, coalesce(c.aggregator, false) AS aggregator, coalesce(c.dyn_abo, false) AS dyn_abo
FROM {{ ref('stg_abo_config') }} c FULL JOIN alle a USING (betreiber)
