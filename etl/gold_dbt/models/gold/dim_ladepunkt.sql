-- ein Eintrag je realem Ladepunkt (aus int_master) mit dem aktuellen Status seiner Statusquelle.
-- Gebaut nach den tagesweisen Modellen (tag nach_tagesweise), damit der Status vom selben Lauf stammt.
-- Aktueller Status = offener Abschnitt des letzten Tages in fct_status_intervall; leer = keine Statusdaten.
{{ config(tags=['nach_tagesweise']) }}
WITH jetzt AS (
    SELECT quelle, point_id, status, kategorie, seit
    FROM {{ ref('fct_status_intervall') }}
    WHERE offen AND datum = (SELECT max(datum) FROM {{ ref('fct_status_intervall') }})
    QUALIFY row_number() OVER (PARTITION BY quelle, point_id ORDER BY von DESC) = 1)
SELECT m.* RENAME (betreiber AS quelle, status_betreiber AS status_quelle),
       j.status AS status_aktuell, j.kategorie AS status_kategorie, j.seit AS status_seit
FROM {{ ref('int_master') }} m
LEFT JOIN jetzt j ON j.quelle = m.status_betreiber AND j.point_id = m.status_point_id
