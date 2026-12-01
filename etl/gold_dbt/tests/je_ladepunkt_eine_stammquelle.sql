-- jeder reale Ladepunkt hat genau eine Stammquelle und höchstens eine Statusquelle
SELECT master_id, count(*) FILTER (WHERE ist_stammquelle) AS stamm, count(*) FILTER (WHERE ist_statusquelle) AS status
FROM {{ ref('map_ladepunkt_zuordnung') }}
GROUP BY master_id
HAVING stamm <> 1 OR status > 1
