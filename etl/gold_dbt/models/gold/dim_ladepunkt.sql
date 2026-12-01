SELECT * RENAME (betreiber AS quelle, status_betreiber AS status_quelle) FROM {{ ref('int_master') }}
