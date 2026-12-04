-- Abos mit Feed-Qualität der dyn-Angebote aus den Gesamtständen (SCHEMA.md 4.11), Fenster: letzte 7 Tage vor dem
-- Stand, frühestens ab der ersten Gesamtstand-Aufzeichnung. Abstand = größte Zeit ohne vollständigen Gesamtstand
-- (Fensterbeginn und Stand zählen als Grenzen).
WITH g AS (SELECT * FROM {{ ref('stg_silver_gesamtstaende') }} WHERE fetched_utc <= {{ stand() }}),
     f AS (SELECT greatest({{ stand() }} - INTERVAL 7 DAY, min(fetched_utc)) AS von FROM g),
     w AS (SELECT g.* FROM g, f WHERE g.fetched_utc >= f.von),
     t AS (SELECT betreiber, fetched_utc AS t FROM w WHERE vollstaendig),
     ab AS (SELECT betreiber, max(epoch(n - t)) / 3600 AS max_abstand_h
            FROM (SELECT betreiber, t, lead(t) OVER (PARTITION BY betreiber ORDER BY t) AS n
                  FROM (SELECT betreiber, t FROM t
                        UNION ALL SELECT a.betreiber, f.von FROM {{ ref('int_abo') }} a, f WHERE a.dyn_abo
                        UNION ALL SELECT a.betreiber, {{ stand() }} FROM {{ ref('int_abo') }} a WHERE a.dyn_abo))
            WHERE n IS NOT NULL GROUP BY 1),
     q AS (SELECT betreiber, count(*) FILTER (WHERE vollstaendig) AS n_voll,
                  count(*) FILTER (WHERE protokoll LIKE 'snapshot%' AND NOT vollstaendig) AS n_teil,
                  max(fetched_utc) FILTER (WHERE vollstaendig) AS letzter,
                  bool_or(NOT container) AS ohne_container,
                  sum(n_korrektur) AS korrekturen, sum(n_nicht_gemeldet) AS nicht_gemeldet
           FROM w GROUP BY 1),
     z AS (SELECT a.betreiber,
                  round(coalesce(q.n_voll, 0) / nullif(epoch({{ stand() }} - f.von) / 86400, 0), 1) AS gesamtstand_je_tag,
                  round(ab.max_abstand_h, 1) AS gesamtstand_max_abstand_h,
                  q.letzter AS gesamtstand_letzter,
                  CAST(coalesce(q.n_teil, 0) AS INTEGER) AS gesamtstand_teilweise,
                  CAST(coalesce(q.korrekturen, 0) AS INTEGER) AS gesamtstand_korrekturen,
                  CAST(coalesce(q.nicht_gemeldet, 0) AS INTEGER) AS gesamtstand_nicht_gemeldet,
                  coalesce(q.ohne_container, false) AS ohne_container,
                  CASE WHEN epoch({{ stand() }} - f.von) < 6 * 3600 THEN NULL
                       WHEN q.ohne_container THEN 'ohne messageContainer'
                       WHEN coalesce(q.n_voll, 0) = 0 AND q.n_teil > 0 THEN 'falsch gekennzeichnet'
                       WHEN coalesce(q.n_voll, 0) = 0 THEN 'keine'
                       WHEN ab.max_abstand_h > {{ var('gesamtstand_max_h') }} THEN 'zu selten'
                       ELSE 'ok' END AS gesamtstand_bewertung
           FROM {{ ref('int_abo') }} a CROSS JOIN f
           LEFT JOIN q USING (betreiber) LEFT JOIN ab USING (betreiber)
           WHERE a.dyn_abo AND f.von IS NOT NULL)
SELECT a.* RENAME (betreiber AS quelle), z.* EXCLUDE (betreiber)
FROM {{ ref('int_abo') }} a LEFT JOIN z USING (betreiber)
