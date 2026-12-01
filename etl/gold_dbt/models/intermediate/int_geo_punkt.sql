-- Kreis je Koordinate: Punkt-in-Polygon über NUTS-3-Grenzkanten (Paritätsregel).
-- Knapp außerhalb der Grenzlinie (Küste, Landesgrenze): Kreis des nächsten zugeordneten Punkts bis ca. 5 km.
-- Inkrementell: je Lauf nur neue Koordinaten; noch nicht zugeordnete werden erneut versucht.
{{ config(materialized='incremental', unique_key=['lat', 'lon'], incremental_strategy='delete+insert') }}
WITH pts AS (
        SELECT DISTINCT lat, lon FROM {{ ref('int_lp_basis') }} lp
        WHERE lat IS NOT NULL AND lon IS NOT NULL
        {% if is_incremental() %}
          AND NOT EXISTS (SELECT 1 FROM {{ this }} g WHERE g.lat = lp.lat AND g.lon = lp.lon)
        {% endif %}),
     k AS (SELECT * FROM {{ ref('stg_nuts_kanten') }}),
     b AS (SELECT nuts_id, min(least(x1, x2)) x0, max(greatest(x1, x2)) x9,
                  min(least(y1, y2)) y0, max(greatest(y1, y2)) y9 FROM k GROUP BY 1),
     c AS (SELECT p.lat, p.lon, b.nuts_id FROM pts p JOIN b
           ON p.lon BETWEEN b.x0 AND b.x9 AND p.lat BETWEEN b.y0 AND b.y9),
     h AS (SELECT c.lat, c.lon, c.nuts_id, count(*) n FROM c JOIN k
           ON k.nuts_id = c.nuts_id AND c.lat >= least(k.y1, k.y2) AND c.lat < greatest(k.y1, k.y2)
              AND c.lon < k.x1 + (c.lat - k.y1) * (k.x2 - k.x1) / (k.y2 - k.y1)
           GROUP BY ALL HAVING n % 2 = 1),
     neu AS (SELECT p.lat, p.lon, min(h.nuts_id) AS kreis_id,
                    CASE WHEN min(h.nuts_id) IS NOT NULL THEN 'koordinaten' END AS methode
             FROM pts p LEFT JOIN h USING (lat, lon) GROUP BY ALL),
     o AS (SELECT * FROM neu
           {% if is_incremental() %}
           UNION ALL SELECT lat, lon, kreis_id, methode FROM {{ this }} WHERE kreis_id IS NULL
           {% endif %}),
     ref AS (SELECT * FROM neu WHERE methode = 'koordinaten'
             {% if is_incremental() %}
             UNION ALL SELECT lat, lon, kreis_id, methode FROM {{ this }} WHERE methode = 'koordinaten'
             {% endif %}),
     n AS (SELECT u.lat, u.lon,
                  arg_min(r.kreis_id, (r.lat - u.lat) ^ 2 + ((r.lon - u.lon) * cos(radians(u.lat))) ^ 2) AS kreis_id
           FROM o u JOIN ref r
             ON r.lat BETWEEN u.lat - 0.045 AND u.lat + 0.045 AND r.lon BETWEEN u.lon - 0.075 AND u.lon + 0.075
           WHERE u.kreis_id IS NULL GROUP BY ALL)
SELECT o.lat, o.lon, coalesce(n.kreis_id, o.kreis_id) AS kreis_id,
       CASE WHEN n.kreis_id IS NOT NULL THEN 'naechster_punkt' ELSE o.methode END AS methode
FROM o LEFT JOIN n USING (lat, lon)
