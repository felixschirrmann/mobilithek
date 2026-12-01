-- Kreis / Bundesland aus Koordinaten; Ersatz: gemeldeter NUTS-Code
WITH x AS (SELECT lp.*, g.kreis_id AS kreis_geo, g.methode,
                  CASE WHEN lp.nuts_gemeldet LIKE 'DE%' THEN lp.nuts_gemeldet END AS nuts_de
           FROM {{ ref('int_lp_basis') }} lp LEFT JOIN {{ ref('int_geo_punkt') }} g USING (lat, lon)),
     nuts AS (SELECT * FROM {{ ref('stg_nuts') }})
SELECT x.* EXCLUDE (kreis_geo, nuts_de, methode),
       coalesce(x.kreis_geo, n2.nuts_id) AS kreis_id, coalesce(n1.kreis, n2.kreis) AS kreis,
       coalesce(n1.bundesland_id, n2.bundesland_id, n3.bundesland_id) AS bundesland_id,
       coalesce(n1.bundesland, n2.bundesland, n3.bundesland) AS bundesland,
       CASE WHEN x.kreis_geo IS NOT NULL THEN x.methode WHEN n3.bundesland IS NOT NULL THEN 'nuts_gemeldet' END AS geo_quelle
FROM x
LEFT JOIN nuts n1 ON n1.nuts_id = x.kreis_geo
LEFT JOIN nuts n2 ON n2.nuts_id = x.nuts_de AND x.kreis_geo IS NULL
LEFT JOIN (SELECT DISTINCT bundesland_id, bundesland FROM nuts) n3
       ON n3.bundesland_id = left(x.nuts_de, 3) AND x.kreis_geo IS NULL
