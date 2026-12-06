-- ein Eintrag je realem Ladepunkt: Stammdaten der Stammquelle, Quellenliste, Statusquelle
WITH z AS (SELECT * FROM {{ ref('int_zuordnung') }}),
     lp AS (SELECT * FROM {{ ref('int_lp') }}),
     q AS (SELECT master_id, count(*) n_quellen, string_agg(betreiber, ',' ORDER BY betreiber) quellen,
                  bool_or(gemeldet) gemeldet, any_value(betreiber) FILTER (WHERE ist_statusquelle) status_betreiber,
                  any_value(point_id) FILTER (WHERE ist_statusquelle) status_point_id
           FROM z GROUP BY 1),
     e AS (SELECT z.master_id, min(lp.erstmals) erstmals FROM z JOIN lp USING (betreiber, point_id) GROUP BY 1)
SELECT z.master_id, lp.evse_id, lp.betreiber, lp.point_id, lp.station_id, lp.site_id, q.gemeldet,
       e.erstmals, CASE WHEN NOT q.gemeldet THEN lp.entfernt END AS entfernt,
       lp.current_type, lp.max_power_kw, lp.max_power_kw_wirksam, lp.max_power_kw_station, lp.ladepunkt_kategorie, lp.connectors, lp.number_of_connectors,
       lp.betreiber_id, lp.betreiber_id_herkunft, lp.betreiber_name, lp.betreiber_name_quelle,
       lp.operator_id, lp.operator_name, lp.site_name, lp.zugang_hinweis, lp.street, lp.postcode, lp.city, lp.lat, lp.lon,
       lp.kreis_id, lp.kreis, lp.bundesland_id, lp.bundesland, lp.geo_quelle, lp.bnetza_id,
       lp.aggregator, q.status_betreiber, q.status_point_id, q.n_quellen, q.quellen
FROM z JOIN lp USING (betreiber, point_id) JOIN q USING (master_id) JOIN e USING (master_id)
WHERE z.ist_stammquelle
