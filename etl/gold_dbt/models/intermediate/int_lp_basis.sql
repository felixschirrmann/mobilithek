-- je Angebotszeile (betreiber = Mobilithek-Angebot, point_id) die jüngste Fassung mit Säule und Standort
WITH v AS (SELECT *, min(gueltig_von) OVER (PARTITION BY betreiber, point_id) AS erstmals
           FROM {{ ref('stg_silver_ladepunkt') }}
           QUALIFY row_number() OVER (PARTITION BY betreiber, point_id ORDER BY gueltig_von DESC) = 1),
     st AS (SELECT * FROM {{ ref('stg_silver_station') }}
            QUALIFY row_number() OVER (PARTITION BY betreiber, station_id ORDER BY gueltig_von DESC) = 1),
     sd AS (SELECT * FROM {{ ref('stg_silver_standort') }}
            QUALIFY row_number() OVER (PARTITION BY betreiber, site_id ORDER BY gueltig_von DESC) = 1)
SELECT v.betreiber, v.point_id, v.station_id, v.site_id, v.evse_id,
       nullif(upper(regexp_replace(v.evse_id, '[^A-Za-z0-9]', '', 'g')), '') AS evse_key,
       v.current_type, v.max_power_kw, {{ ladepunkt_kategorie('v.max_power_kw') }} AS ladepunkt_kategorie,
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
LEFT JOIN sd ON sd.betreiber = v.betreiber AND sd.site_id = v.site_id
LEFT JOIN {{ ref('int_abo') }} a ON a.betreiber = v.betreiber
