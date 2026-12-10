-- Dashboard C – Größte Betreiber: Top 10 je Ladepunktart nach Anzahl Ladepunkte bzw. Ladeleistung wie in Dashboard A
-- (dash_ladepunkt_rang, Datenstand aktuell), mit Ladevorgängen je Ladepunkt und Tag und Dauer je Ladevorgang.
-- anteil_status_pct = Ladepunkt-Tage mit Statusdaten im Verhältnis zu heute gemeldeten Ladepunkten mal Zahl der Tage
-- (neu hinzugekommene Feeds haben damit einen niedrigen Anteil).
-- Betreiber ohne Statusdaten bleiben mit leeren Werten stehen, damit der Rang nicht springt.
WITH
arten(ladepunktart) AS (VALUES ('Gesamt'), ('NLP'), ('SLP'), ('HPC')),
rang AS (
    SELECT name AS betreiber, ladepunktart,
           min(rang) FILTER (WHERE kennzahl = 'Anzahl')       AS rang_anzahl,
           min(rang) FILTER (WHERE kennzahl = 'Ladeleistung') AS rang_leistung
    FROM {{ ref('dash_ladepunkt_rang') }}
    WHERE datenstand = 'aktuell' AND gruppe = 'Betreiber' AND metrik = 'absolut' AND rang <= 10
    GROUP BY name, ladepunktart
),
je_t AS (
    SELECT t.betreiber, a.ladepunktart, sum(t.n) AS n, count(*) AS lp_tage
    FROM {{ ref('int_dash_ladetag') }} t
    JOIN arten a ON a.ladepunktart = 'Gesamt' OR a.ladepunktart = t.lpart
    GROUP BY ALL
),
je_v AS (
    SELECT v.betreiber, a.ladepunktart, median(v.dauer_min) AS dauer_median_min, avg(v.dauer_min) AS dauer_mittel_min
    FROM {{ ref('int_dash_ladevorgang') }} v
    JOIN arten a ON a.ladepunktart = 'Gesamt' OR a.ladepunktart = v.lpart
    GROUP BY ALL
),
tage AS (SELECT count(DISTINCT datum) AS n_tage FROM {{ ref('int_dash_ladetag') }}),
abdeckung AS (   -- Ladepunkt-Tage mit Statusdaten gegenüber heutigem Bestand mal Zahl der Tage
    SELECT coalesce(d.betreiber_name, 'ohne Angabe') AS betreiber, a.ladepunktart,
           100.0 * sum(coalesce(s.tage_mit_status, 0)) / (count(*) * any_value(tage.n_tage)) AS anteil_status_pct
    FROM {{ ref('dim_ladepunkt') }} d
    JOIN arten a ON a.ladepunktart = 'Gesamt' OR a.ladepunktart = {{ ladepunktart('d.max_power_kw') }}
    CROSS JOIN tage
    LEFT JOIN (SELECT master_id, count(*) AS tage_mit_status FROM {{ ref('int_dash_ladetag') }} GROUP BY master_id) s
           USING (master_id)
    WHERE d.gemeldet
    GROUP BY ALL
)
SELECT rang.betreiber, rang.ladepunktart, rang.rang_anzahl, rang.rang_leistung,
       je_t.n AS n_ladevorgaenge, je_t.lp_tage, je_t.n / je_t.lp_tage AS je_lp_tag,
       je_v.dauer_median_min, je_v.dauer_mittel_min,
       coalesce(abdeckung.anteil_status_pct, 0) AS anteil_status_pct,
       {{ ladepunktart_sort('rang.ladepunktart') }} AS ladepunktart_sort
FROM rang
LEFT JOIN je_t USING (betreiber, ladepunktart)
LEFT JOIN je_v USING (betreiber, ladepunktart)
LEFT JOIN abdeckung USING (betreiber, ladepunktart)
