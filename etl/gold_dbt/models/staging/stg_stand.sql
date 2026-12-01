-- Stand = letzte Abrufzeit in den Silver-Statusdaten (build_gold_dbt.py liest sie aus dem Dateiindex);
-- Zeiträume danach sind offen
{{ config(materialized='table') }}
SELECT {{ stand() }} AS stand
