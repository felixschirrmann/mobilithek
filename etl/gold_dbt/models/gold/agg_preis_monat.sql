-- Preise je Monat, Quelle, Betreiber, Kategorie und Zugangshinweis aus fct_preis: Preis je realem Ladepunkt zum
-- Stichtag (Abschnitt, der zum Stichtag galt; davor der erste), Preisänderungen = Abschnitte, die im Monat beginnen
WITH p AS (SELECT b.monat, ma.betreiber, ma.betreiber_id, ma.betreiber_name, ma.ladepunkt_kategorie, ma.zugang_hinweis,
                  f.kwh_preis, f.minuten_preis, f.blockier_preis, f.blockier_ab_min, f.blockier_bezug, f.grundpreis,
                  f.tageszeitabhaengig AS tageszeit, f.master_id IS NOT NULL AS hat_preis, b.master_id
           FROM {{ ref('int_bestand') }} b JOIN {{ ref('int_master') }} ma USING (master_id)
           JOIN {{ ref('int_monate') }} m USING (monat)
           LEFT JOIN {{ ref('fct_preis') }} f ON f.master_id = b.master_id
                 AND (f.gueltig_von <= m.stichtag OR f.nr = 1) AND (f.gueltig_bis IS NULL OR f.gueltig_bis > m.stichtag)),
     wechsel AS (
        SELECT CAST(date_trunc('month', timezone('{{ var("tz") }}', gueltig_von)) AS DATE) AS monat, master_id,
               count(*) AS n
        FROM {{ ref('fct_preis') }} WHERE ist_aenderung GROUP BY ALL),
     g AS (SELECT p.monat, p.betreiber, p.betreiber_id, p.betreiber_name, p.ladepunkt_kategorie, p.zugang_hinweis,
                  count(*) AS ladepunkte, count(*) FILTER (WHERE hat_preis) AS mit_preis,
                  median(kwh_preis) AS kwh_median, min(kwh_preis) AS kwh_min, max(kwh_preis) AS kwh_max,
                  round(100.0 * count(*) FILTER (WHERE minuten_preis > 0) / nullif(count(*) FILTER (WHERE hat_preis), 0), 1)
                      AS minutenpreis_anteil_pct,
                  median(minuten_preis) FILTER (WHERE minuten_preis > 0) AS minutenpreis_median,
                  round(100.0 * count(blockier_preis) / nullif(count(*) FILTER (WHERE hat_preis), 0), 1)
                      AS blockier_anteil_pct,
                  median(blockier_preis) AS blockier_median, median(blockier_ab_min) AS blockier_ab_min_median,
                  mode(blockier_bezug) AS blockier_bezug,
                  median(grundpreis) FILTER (WHERE grundpreis > 0) AS grundpreis_median,
                  round(100.0 * count(*) FILTER (WHERE tageszeit) / nullif(count(*) FILTER (WHERE hat_preis), 0), 1)
                      AS tageszeit_anteil_pct,
                  CAST(coalesce(sum(w.n), 0) AS INTEGER) AS preisaenderungen
           FROM p LEFT JOIN wechsel w USING (monat, master_id) GROUP BY ALL)
SELECT m.monat_txt AS monat, m.stichtag, g.* EXCLUDE (monat) RENAME (betreiber AS quelle),
       g.kwh_median - lag(g.kwh_median) OVER (PARTITION BY g.betreiber, g.betreiber_id, g.betreiber_name,
                                              g.ladepunkt_kategorie, g.zugang_hinweis ORDER BY g.monat) AS kwh_median_aenderung
FROM g JOIN {{ ref('int_monate') }} m USING (monat)
