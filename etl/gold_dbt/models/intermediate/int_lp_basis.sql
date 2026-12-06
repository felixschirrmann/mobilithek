-- je Angebotszeile (betreiber = Mobilithek-Angebot, point_id) die jüngste Fassung mit Säule und Standort
-- max_power_kw_wirksam: Nennleistung, anteilig begrenzt auf die gemeldete Gesamtleistung der Säule (totalMaximumPower),
--   wenn diese plausibel ist: > 0, kleiner als die Summe der Nennleistungen der gemeldeten Ladepunkte der Säule und
--   mindestens so groß wie der größte einzelne Ladepunkt (sonst fehlt sie, ist nur aufaddiert oder hat einen
--   Einheitenfehler, z. B. eround/enio Faktor ~1000 -> ignorieren). db/SCHEMA.md 4.12.
-- max_power_kw_station: Gesamtleistung der Säule, so wie gemeldet (ohne Plausibilitätsprüfung), anteilig nach
--   Nennleistung auf ihre Ladepunkte verteilt; ohne Gesamtleistung (leer oder 0) die Nennleistung. Summe je Säule =
--   gemeldete Gesamtleistung. KPI Ladeleistung im Dashboard A. db/SCHEMA.md 4.12.
WITH v AS (SELECT *, min(gueltig_von) OVER (PARTITION BY betreiber, point_id) AS erstmals
           FROM {{ ref('stg_silver_ladepunkt') }}
           QUALIFY row_number() OVER (PARTITION BY betreiber, point_id ORDER BY gueltig_von DESC) = 1),
     st AS (SELECT * FROM {{ ref('stg_silver_station') }}
            QUALIFY row_number() OVER (PARTITION BY betreiber, station_id ORDER BY gueltig_von DESC) = 1),
     sd AS (SELECT * FROM {{ ref('stg_silver_standort') }}
            QUALIFY row_number() OVER (PARTITION BY betreiber, site_id ORDER BY gueltig_von DESC) = 1),
     -- Summe und größter Ladepunkt je Säule, nur gemeldete Ladepunkte mit Leistungsangabe
     ss AS (SELECT betreiber, station_id, sum(max_power_kw) AS summe_kw, max(max_power_kw) AS groesster_kw
            FROM v WHERE gueltig_bis IS NULL AND max_power_kw > 0 GROUP BY ALL),
     faktor AS (SELECT st.betreiber, st.station_id, st.total_max_kw / ss.summe_kw AS faktor
                FROM st JOIN ss USING (betreiber, station_id)
                WHERE st.total_max_kw > 0 AND st.total_max_kw < ss.summe_kw AND st.total_max_kw >= ss.groesster_kw),
     faktor_st AS (SELECT st.betreiber, st.station_id, st.total_max_kw / ss.summe_kw AS faktor
                   FROM st JOIN ss USING (betreiber, station_id) WHERE st.total_max_kw > 0)
SELECT v.betreiber, v.point_id, v.station_id, v.site_id, v.evse_id,
       nullif(upper(regexp_replace(v.evse_id, '[^A-Za-z0-9]', '', 'g')), '') AS evse_key,
       v.current_type, v.max_power_kw, {{ ladepunkt_kategorie('v.max_power_kw') }} AS ladepunkt_kategorie,
       CASE WHEN v.max_power_kw > 0 THEN v.max_power_kw * coalesce(f.faktor, 1) END AS max_power_kw_wirksam,
       CASE WHEN v.max_power_kw > 0 THEN v.max_power_kw * coalesce(fs.faktor, 1) END AS max_power_kw_station,
       v.connectors, v.number_of_connectors,
       v.gueltig_bis IS NULL AS gemeldet, v.erstmals, v.gueltig_bis AS entfernt,
       coalesce(st.operator_id, sd.operator_id) AS operator_id, coalesce(st.operator_name, sd.operator_name) AS operator_name,
       sd.owner_name,
       sd.site_name, {{ zugang_hinweis('sd.site_name') }} AS zugang_hinweis, coalesce(st.street, sd.street) AS street, coalesce(st.postcode, sd.postcode) AS postcode,
       coalesce(st.city, sd.city) AS city, coalesce(st.lat, sd.lat) AS lat, coalesce(st.lon, sd.lon) AS lon,
       coalesce(st.nuts, sd.nuts) AS nuts_gemeldet, st.bnetza_id,
       coalesce(a.aggregator, false) AS aggregator, coalesce(a.dyn_abo AND a.abostart IS NOT NULL, false) AS hat_dyn
FROM v
LEFT JOIN st USING (betreiber, station_id)
LEFT JOIN faktor f USING (betreiber, station_id)
LEFT JOIN faktor_st fs USING (betreiber, station_id)
LEFT JOIN sd ON sd.betreiber = v.betreiber AND sd.site_id = v.site_id
LEFT JOIN {{ ref('int_abo') }} a ON a.betreiber = v.betreiber
