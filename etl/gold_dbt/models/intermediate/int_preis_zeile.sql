-- Preiszeilen aus Silver (dyn und stat) mit Tageszeitfenster als TIME
SELECT quelle, betreiber, point_id, gueltig_ab, price_type, value, from_minute, valid_from, valid_to,
       time_from IS NOT NULL AS tageszeit,
       try_cast(left(time_from, 8) AS TIME) AS tf, try_cast(left(time_to, 8) AS TIME) AS tt
FROM {{ ref('stg_silver_preise') }}
