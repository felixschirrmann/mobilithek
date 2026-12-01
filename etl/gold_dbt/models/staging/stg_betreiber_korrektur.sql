-- Korrekturregeln für Betreibernamen (db/SCHEMA.md 4.9); nr = Reihenfolge in der Datei (erste passende Regel gilt)
{{ config(materialized='table') }}
SELECT row_number() OVER () AS nr, nullif(trim(betreiber_id), '') AS betreiber_id,
       nullif(trim(name_muster), '') AS name_muster, trim(betreiber_name) AS betreiber_name
FROM read_csv('{{ pfad("ref") }}/betreiber_korrektur.csv', header = true, all_varchar = true, comment = '#')
WHERE nullif(trim(betreiber_name), '') IS NOT NULL
