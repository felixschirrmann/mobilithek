-- Abruflücken der dyn-Abos länger als var('luecke_s'); die letzte reicht bis zum Stand
WITH ok AS (SELECT regexp_replace(name, '_dyn$', '') AS betreiber, ts_utc
            FROM {{ ref('stg_polls') }} WHERE http IN {{ var('ok_http') }}),
     g AS (SELECT betreiber, ts_utc AS von,
                  coalesce(lead(ts_utc) OVER (PARTITION BY betreiber ORDER BY ts_utc),
                           (SELECT stand FROM {{ ref('stg_stand') }})) AS bis
           FROM ok)
SELECT betreiber AS quelle, von, bis, round(epoch(bis - von) / 60, 1) AS dauer_min
FROM g WHERE epoch(bis - von) > {{ var('luecke_s') }}
