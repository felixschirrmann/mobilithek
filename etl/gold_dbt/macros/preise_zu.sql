{#- Preise, die zum Zeitpunkt t galten (Tageszeit t_tag).
    src: Relation oder (Unterabfrage) mit den Spalten id, betreiber, point_id, t, t_tag.
    Vorrang: dyn-Preis vor stat-Preis; gibt es zu t noch keinen, gilt der erste bekannte.
    Mehrere passende Zeilen (z. B. je Zahlungsmittel) -> günstigste.
    Ergebnis je id: preis_quelle, kwh_preis, minuten_preis, blockier_preis, blockier_ab_min, grundpreis, tageszeitabhaengig -#}
{% macro preise_zu(src) -%}
WITH pz_dyn AS (SELECT betreiber, point_id, gueltig_ab FROM {{ ref('int_preis_stand') }} WHERE quelle = 'dyn'),
     pz_stat AS (SELECT betreiber, point_id, gueltig_ab FROM {{ ref('int_preis_stand') }} WHERE quelle = 'stat'),
     pz_dyn_first AS (SELECT betreiber, point_id, min(gueltig_ab) AS g FROM pz_dyn GROUP BY ALL),
     pz_stat_first AS (SELECT betreiber, point_id, min(gueltig_ab) AS g FROM pz_stat GROUP BY ALL),
     a AS (SELECT s.*, d.gueltig_ab AS gd, st.gueltig_ab AS gs FROM {{ src }} s
           ASOF LEFT JOIN pz_dyn d ON d.betreiber = s.betreiber AND d.point_id = s.point_id AND s.t >= d.gueltig_ab
           ASOF LEFT JOIN pz_stat st ON st.betreiber = s.betreiber AND st.point_id = s.point_id AND s.t >= st.gueltig_ab),
     b AS (SELECT a.id, a.betreiber, a.point_id, a.t, a.t_tag,
                  CASE WHEN gd IS NOT NULL THEN 'dyn' WHEN gs IS NOT NULL THEN 'stat'
                       WHEN fd.g IS NOT NULL THEN 'dyn' WHEN fs.g IS NOT NULL THEN 'stat' END AS quelle,
                  coalesce(gd, gs, fd.g, fs.g) AS g
           FROM a LEFT JOIN pz_dyn_first fd USING (betreiber, point_id)
           LEFT JOIN pz_stat_first fs USING (betreiber, point_id)),
     r AS (SELECT b.id, b.quelle, p.price_type, p.value, coalesce(p.from_minute, 0) AS ab, p.tageszeit,
                  (p.tf IS NULL OR p.tt IS NULL OR CASE WHEN p.tf <= p.tt THEN b.t_tag BETWEEN p.tf AND p.tt
                                                        ELSE b.t_tag >= p.tf OR b.t_tag <= p.tt END)
                  AND (p.valid_from IS NULL OR p.valid_from <= b.t) AND (p.valid_to IS NULL OR p.valid_to > b.t) AS ok
           FROM b LEFT JOIN {{ ref('int_preis_zeile') }} p ON p.quelle = b.quelle AND p.betreiber = b.betreiber
                AND p.point_id = b.point_id AND p.gueltig_ab = b.g)
SELECT id, any_value(quelle) AS preis_quelle,
       coalesce(min(value) FILTER (ok AND price_type = 'pricePerKWh' AND ab = 0),
                min(value) FILTER (price_type = 'pricePerKWh' AND ab = 0)) AS kwh_preis,
       coalesce(min(value) FILTER (ok AND price_type = 'pricePerMinute' AND ab = 0),
                min(value) FILTER (price_type = 'pricePerMinute' AND ab = 0)) AS minuten_preis,
       coalesce(min(value) FILTER (ok AND price_type = 'pricePerMinute' AND ab > 0 AND value > 0),
                min(value) FILTER (price_type = 'pricePerMinute' AND ab > 0 AND value > 0)) AS blockier_preis,
       coalesce(min(ab) FILTER (ok AND price_type = 'pricePerMinute' AND ab > 0 AND value > 0),
                min(ab) FILTER (price_type = 'pricePerMinute' AND ab > 0 AND value > 0)) AS blockier_ab_min,
       coalesce(min(value) FILTER (ok AND price_type IN ('basePrice', 'flatRate')),
                min(value) FILTER (price_type IN ('basePrice', 'flatRate'))) AS grundpreis,
       coalesce(bool_or(tageszeit), false) AS tageszeitabhaengig
FROM r GROUP BY id
{%- endmacro %}
