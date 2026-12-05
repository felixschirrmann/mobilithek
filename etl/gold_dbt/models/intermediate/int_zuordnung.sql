-- jede Angebotszeile -> realer Ladepunkt (master_id = EVSE-ID ohne Sonderzeichen, sonst quelle:point_id)
-- Stammquelle: gemeldet vor entfernt, Betreiber vor Sammelanbieter, mit dyn-Daten vor ohne
-- Statusquelle: unter denen mit dyn-Daten ebenso
WITH m AS (SELECT *, coalesce(evse_key, betreiber || ':' || point_id) AS master_id FROM {{ ref('int_lp') }})
SELECT betreiber, point_id, master_id, evse_id, ladepunkt_kategorie, aggregator, gemeldet, hat_dyn,
       row_number() OVER (PARTITION BY master_id ORDER BY gemeldet DESC, aggregator, hat_dyn DESC, betreiber, point_id) = 1
           AS ist_stammquelle,
       hat_dyn AND row_number() OVER (PARTITION BY master_id ORDER BY hat_dyn DESC, gemeldet DESC, aggregator,
                                      betreiber, point_id) = 1 AS ist_statusquelle
FROM m
