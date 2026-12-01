SELECT z.* RENAME (betreiber AS quelle), b.betreiber_id, b.betreiber_name
FROM {{ ref('int_zuordnung') }} z JOIN {{ ref('int_bz') }} b USING (betreiber, point_id)
