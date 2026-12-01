-- Preise je Monat, Quelle, Betreiber und Kategorie: Preis je realem Ladepunkt zum Stichtag (12 Uhr Ortszeit),
-- aus der Stammquelle, sonst der Statusquelle; Preisänderungen = neue Preisstände mit anderem Inhalt im Monat
WITH pm_in AS MATERIALIZED (
        SELECT row_number() OVER () AS id, b.monat, b.master_id, ma.betreiber, ma.point_id, ma.status_betreiber,
               ma.status_point_id, ma.betreiber_id, ma.betreiber_name, ma.ladepunkt_kategorie, m.stichtag AS t,
               TIME '12:00' AS t_tag
        FROM {{ ref('int_bestand') }} b JOIN {{ ref('int_master') }} ma USING (master_id)
        JOIN {{ ref('int_monate') }} m USING (monat)),
     pm_a AS ({{ preise_zu('(SELECT id, betreiber, point_id, t, t_tag FROM pm_in)') }}),
     pm_b AS ({{ preise_zu('(SELECT id, status_betreiber AS betreiber, status_point_id AS point_id, t, t_tag FROM pm_in '
                           ~ 'WHERE status_betreiber IS NOT NULL)') }}),
     -- Inhalt eines Preisstands ohne valid_from/valid_to (chargecloud verschiebt sie täglich ohne Preisänderung)
     pz_sig AS (SELECT quelle, betreiber, point_id, gueltig_ab,
                       md5(string_agg(concat_ws('/', price_type, value, from_minute, tf, tt), '|'
                                      ORDER BY price_type, value, from_minute, tf, tt)) AS sig
                FROM {{ ref('int_preis_zeile') }} GROUP BY ALL),
     p AS (SELECT i.*, CASE WHEN a.preis_quelle IS NOT NULL THEN a.kwh_preis ELSE b.kwh_preis END AS kwh_preis,
                  CASE WHEN a.preis_quelle IS NOT NULL THEN a.minuten_preis ELSE b.minuten_preis END AS minuten_preis,
                  CASE WHEN a.preis_quelle IS NOT NULL THEN a.blockier_preis ELSE b.blockier_preis END AS blockier_preis,
                  CASE WHEN a.preis_quelle IS NOT NULL THEN a.blockier_ab_min ELSE b.blockier_ab_min END AS blockier_ab_min,
                  CASE WHEN a.preis_quelle IS NOT NULL THEN a.grundpreis ELSE b.grundpreis END AS grundpreis,
                  CASE WHEN a.preis_quelle IS NOT NULL THEN a.tageszeitabhaengig ELSE b.tageszeitabhaengig END AS tageszeit,
                  coalesce(a.preis_quelle, b.preis_quelle) IS NOT NULL AS hat_preis
           FROM pm_in i LEFT JOIN pm_a a USING (id) LEFT JOIN pm_b b USING (id)),
     wechsel AS (   -- Preisänderungen (nicht der erste bekannte Preis) je Ladepunkt und Monat
        SELECT m.monat, z.master_id, count(*) AS n FROM
            (SELECT * FROM (
                SELECT quelle, betreiber, point_id, gueltig_ab, sig,
                       lag(sig) OVER (PARTITION BY quelle, betreiber, point_id ORDER BY gueltig_ab) AS vorher
                FROM pz_sig) WHERE vorher IS NOT NULL AND sig <> vorher) w
        JOIN {{ ref('int_zuordnung') }} z USING (betreiber, point_id)
        JOIN {{ ref('int_monate') }} m ON CAST(date_trunc('month', timezone('{{ var("tz") }}', w.gueltig_ab)) AS DATE) = m.monat
        GROUP BY ALL),
     g AS (SELECT p.monat, p.betreiber, p.betreiber_id, p.betreiber_name, p.ladepunkt_kategorie, count(*) AS ladepunkte,
                  count(*) FILTER (WHERE hat_preis) AS mit_preis,
                  median(kwh_preis) AS kwh_median, min(kwh_preis) AS kwh_min, max(kwh_preis) AS kwh_max,
                  round(100.0 * count(*) FILTER (WHERE minuten_preis > 0) / nullif(count(*) FILTER (WHERE hat_preis), 0), 1)
                      AS minutenpreis_anteil_pct,
                  median(minuten_preis) FILTER (WHERE minuten_preis > 0) AS minutenpreis_median,
                  round(100.0 * count(blockier_preis) / nullif(count(*) FILTER (WHERE hat_preis), 0), 1)
                      AS blockier_anteil_pct,
                  median(blockier_preis) AS blockier_median, median(blockier_ab_min) AS blockier_ab_min_median,
                  median(grundpreis) FILTER (WHERE grundpreis > 0) AS grundpreis_median,
                  round(100.0 * count(*) FILTER (WHERE tageszeit) / nullif(count(*) FILTER (WHERE hat_preis), 0), 1)
                      AS tageszeit_anteil_pct,
                  CAST(coalesce(sum(w.n), 0) AS INTEGER) AS preisaenderungen
           FROM p LEFT JOIN wechsel w USING (monat, master_id) GROUP BY ALL)
SELECT m.monat_txt AS monat, m.stichtag, g.* EXCLUDE (monat) RENAME (betreiber AS quelle),
       g.kwh_median - lag(g.kwh_median) OVER (PARTITION BY g.betreiber, g.betreiber_id, g.betreiber_name,
                                              g.ladepunkt_kategorie ORDER BY g.monat) AS kwh_median_aenderung
FROM g JOIN {{ ref('int_monate') }} m USING (monat)
