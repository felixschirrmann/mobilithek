SELECT * RENAME (betreiber AS quelle) FROM {{ ref('int_abo') }}
