-- Stand = letzte Abrufzeit in den Silver-Statusdaten; Zeiträume danach sind offen
{{ config(materialized='table') }}
SELECT max(fetched_utc) AS stand
FROM read_parquet('{{ pfad("silver") }}/status_events/*/*.parquet', union_by_name = true)
