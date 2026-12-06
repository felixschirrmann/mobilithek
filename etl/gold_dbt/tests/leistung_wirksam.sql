-- dim_ladepunkt.max_power_kw_wirksam (db/SCHEMA.md 4.12): leer genau dann, wenn keine Leistungsangabe; sonst > 0 und
-- höchstens die Nennleistung. Fehlerzeilen = Verstöße.
{{ config(tags=['nach_tagesweise']) }}
SELECT master_id, quelle, station_id, max_power_kw, max_power_kw_wirksam
FROM {{ ref('dim_ladepunkt') }}
WHERE coalesce(max_power_kw > 0, false) <>(max_power_kw_wirksam IS NOT NULL)
   OR max_power_kw_wirksam <= 0
   OR max_power_kw_wirksam > max_power_kw + 1e-9
