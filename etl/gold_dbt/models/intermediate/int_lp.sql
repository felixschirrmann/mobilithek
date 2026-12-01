-- Betreiber je Angebotszeile (db/SCHEMA.md 4.9)
-- betreiber_id: Betreiberkennung der EVSE-ID (CC*XXX), sonst aus point_id, sonst aus operator_id.
--               Oft die Kennung einer Plattform, nicht des Betreibers selbst.
-- betreiber_name: Korrekturregel (etl/ref/betreiber_korrektur.csv; Platzhalter {id} = Betreiber-ID,
--                 {owner} = gemeldeter owner_name, Regel gilt nur, wenn er da ist), sonst gemeldeter Name in der häufigsten
--                 Schreibweise, sonst häufigster Name der ID, sonst die Quelle.
WITH a AS (SELECT lp.*, coalesce(evse_key, '') ek,
                  upper(regexp_replace(coalesce(point_id, ''), '[^A-Za-z0-9]', '', 'g')) pk,
                  upper(regexp_replace(coalesce(operator_id, ''), '[^A-Za-z0-9]', '', 'g')) ok,
                  nullif(trim(regexp_replace(operator_name, '\s+', ' ', 'g')), '') AS name_roh,
                  nullif(trim(regexp_replace(owner_name, '\s+', ' ', 'g')), '') AS owner_roh
           FROM {{ ref('int_lp_geo') }} lp),
     b AS (SELECT a.*, CASE WHEN regexp_matches(ek, '^[A-Z]{2}[A-Z0-9]{3}E') THEN 'evse'
                            WHEN regexp_matches(pk, '^[A-Z]{2}[A-Z0-9]{3}E[A-Z0-9]') THEN 'point_id'
                            WHEN regexp_matches(ok, '^[A-Z]{2}[A-Z0-9]{3}$|^[A-Z0-9]{3}$') THEN 'operator_id'
                       END AS betreiber_id_herkunft FROM a),
     c AS (SELECT b.*, CASE betreiber_id_herkunft WHEN 'evse' THEN left(ek, 5) WHEN 'point_id' THEN left(pk, 5)
                            WHEN 'operator_id' THEN CASE WHEN length(ok) = 3 THEN 'DE' || ok ELSE ok END END k,
                  nullif(regexp_replace(lower(name_roh), '[^a-z0-9äöüß]', '', 'g'), '') nk FROM b),
     d AS (SELECT c.* EXCLUDE (k), CASE WHEN k IS NOT NULL THEN left(k, 2) || '*' || substr(k, 3, 3) END AS betreiber_id
           FROM c),
     r AS (SELECT d.betreiber, d.point_id,
                  arg_min(replace(replace(g.betreiber_name, '{id}', coalesce(d.betreiber_id, '?')),
                                  '{owner}', coalesce(d.owner_roh, '?')), g.nr) AS name_regel
           FROM d JOIN {{ ref('stg_betreiber_korrektur') }} g
             ON (g.betreiber_id IS NULL OR g.betreiber_id = d.betreiber_id)
            AND (g.name_muster IS NULL OR d.name_roh ILIKE g.name_muster)
            AND (d.owner_roh IS NOT NULL OR g.betreiber_name NOT LIKE '%{owner}%')  -- {owner}-Regel nur mit owner_name
           GROUP BY ALL),
     v AS (SELECT nk, first(name_roh ORDER BY n DESC, name_roh) AS name_haeufig   -- Gleichstand: alphabetisch erste
           FROM (SELECT nk, name_roh, count(*) n FROM d WHERE nk IS NOT NULL GROUP BY ALL) GROUP BY nk),
     i AS (SELECT betreiber_id, first(name_roh ORDER BY n DESC, name_roh) AS name_id
           FROM (SELECT betreiber_id, name_roh, count(*) n FROM d
                 WHERE betreiber_id IS NOT NULL AND name_roh IS NOT NULL GROUP BY ALL) GROUP BY betreiber_id)
SELECT d.* EXCLUDE (ek, pk, ok, nk, owner_roh),
       coalesce(r.name_regel, v.name_haeufig, i.name_id, d.betreiber) AS betreiber_name,
       CASE WHEN r.name_regel IS NOT NULL THEN 'korrektur' WHEN v.name_haeufig IS NOT NULL THEN 'gemeldet'
            WHEN i.name_id IS NOT NULL THEN 'id' ELSE 'quelle' END AS betreiber_name_quelle
FROM d
LEFT JOIN r USING (betreiber, point_id)
LEFT JOIN v USING (nk)
LEFT JOIN i ON i.betreiber_id = d.betreiber_id
