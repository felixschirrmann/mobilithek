-- Preisverlauf je realem Ladepunkt: ein Abschnitt gueltig_von..gueltig_bis je echter Preisänderung.
-- Preisquelle: die Stammquelle, wenn sie Preise liefert, sonst die Statusquelle.
-- Preise wie in fct_ladevorgang (macros/preise_zu.sql: dyn vor stat, günstigste passende Zeile), Tageszeit 12 Uhr.
-- Geprüft wird an jedem Zeitpunkt, an dem sich der Preis ändern kann: neuer Preisstand (dyn oder stat) sowie
-- Beginn und Ende der Gültigkeit einzelner Preiszeilen (valid_from/valid_to). Ein neuer Abschnitt beginnt nur, wenn sich
-- kWh-, Minuten-, Blockier- oder Grundpreis, Blockier-Beginn/-Bezug oder die Tageszeitabhängigkeit ändern;
-- neu veröffentlichte Stände mit gleichem Preis zählen nicht. Vor dem ersten Abschnitt gilt der erste.
-- ist_aenderung: nur Abschnitte, deren Preis aus derselben Herkunft (dyn/stat) kommt wie davor. Der einmalige Wechsel
-- von stat zu dyn (erster dyn-Preis) ist keine Tarifänderung, obwohl die Werte oft in der Darstellung abweichen.
WITH stand AS (SELECT * FROM {{ ref('int_preis_stand') }}),
     q0 AS (SELECT master_id, betreiber, point_id, 1 AS rang FROM {{ ref('int_master') }}
            UNION ALL
            SELECT master_id, status_betreiber, status_point_id, 2 FROM {{ ref('int_master') }}
            WHERE status_betreiber IS NOT NULL),
     q AS (SELECT q0.master_id, q0.betreiber, q0.point_id FROM q0
           SEMI JOIN stand USING (betreiber, point_id)
           QUALIFY row_number() OVER (PARTITION BY master_id ORDER BY rang) = 1),
     erster AS (SELECT betreiber, point_id, min(gueltig_ab) AS ab FROM stand GROUP BY ALL),
     t AS (SELECT DISTINCT q.master_id, q.betreiber, q.point_id, x.t
           FROM q JOIN (SELECT betreiber, point_id, gueltig_ab AS t FROM stand
                        UNION ALL SELECT betreiber, point_id, valid_from FROM {{ ref('int_preis_zeile') }}
                        WHERE valid_from IS NOT NULL
                        UNION ALL SELECT betreiber, point_id, valid_to FROM {{ ref('int_preis_zeile') }}
                        WHERE valid_to IS NOT NULL) x USING (betreiber, point_id)
           JOIN erster e USING (betreiber, point_id)
           WHERE x.t >= e.ab AND x.t <= {{ stand() }}),
     pf_in AS MATERIALIZED (
        SELECT row_number() OVER () AS id, master_id, betreiber, point_id, t, TIME '12:00' AS t_tag FROM t),
     pf_out AS ({{ preise_zu('(SELECT id, betreiber, point_id, t, t_tag FROM pf_in)') }}),
     w AS (SELECT i.master_id, i.betreiber, i.point_id, i.t, p.* EXCLUDE (id),
                  {'k': p.kwh_preis, 'm': p.minuten_preis, 'b': p.blockier_preis, 'ba': p.blockier_ab_min, 'bb': p.blockier_bezug,
                   'g': p.grundpreis, 'tz': p.tageszeitabhaengig} AS preis
           FROM pf_in i JOIN pf_out p USING (id)),
     a AS (SELECT * FROM w
           QUALIFY preis IS DISTINCT FROM lag(preis) OVER (PARTITION BY master_id ORDER BY t)),
     n AS (SELECT *, row_number() OVER (PARTITION BY master_id ORDER BY t) AS nr,
                  lead(t) OVER (PARTITION BY master_id ORDER BY t) AS gueltig_bis,
                  lag(preis_quelle) OVER (PARTITION BY master_id ORDER BY t) AS preis_quelle_vorher
           FROM a)
SELECT n.master_id, n.nr, n.t AS gueltig_von, n.gueltig_bis,
       n.nr > 1 AND n.preis_quelle = n.preis_quelle_vorher AS ist_aenderung,
       n.betreiber AS quelle, n.point_id, n.preis_quelle,
       ma.betreiber_id, ma.betreiber_name, ma.ladepunkt_kategorie, ma.current_type, ma.zugang_hinweis,
       n.kwh_preis, n.minuten_preis, n.blockier_preis, n.blockier_ab_min, n.blockier_bezug, n.grundpreis, n.tageszeitabhaengig
FROM n JOIN {{ ref('int_master') }} ma USING (master_id)
