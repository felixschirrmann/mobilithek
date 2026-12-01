-- reale Ladepunkte, die zum Stichtag eines Monats in mindestens einer Quelle geliefert wurden
SELECT DISTINCT m.monat, z.master_id
FROM {{ ref('int_monate') }} m
JOIN {{ ref('stg_silver_ladepunkt') }} l ON l.gueltig_von <= m.stichtag AND (l.gueltig_bis IS NULL OR l.gueltig_bis > m.stichtag)
JOIN {{ ref('int_zuordnung') }} z USING (betreiber, point_id)
