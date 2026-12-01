-- Betreiber je Angebotszeile = Betreiber des realen Ladepunkts (einheitlich über alle Quellen)
SELECT z.betreiber, z.point_id, ma.betreiber_id, ma.betreiber_name
FROM {{ ref('int_zuordnung') }} z JOIN {{ ref('int_master') }} ma USING (master_id)
