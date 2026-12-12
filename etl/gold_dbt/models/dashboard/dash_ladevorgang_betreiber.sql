-- Dashboard C – Größte Betreiber je Monat: Top 10 je Ladepunktart nach Anzahl Ladepunkte bzw. Ladeleistung wie in
-- Dashboard A (dash_ladepunkt_rang; abgeschlossener Monat: Bestand am Monatsende, laufender Monat: aktuell), mit
-- Ladevorgängen je Ladepunkt und Tag und Dauer je Ladevorgang.
-- anteil_status_pct = Ladepunkt-Tage mit Statusdaten im Verhältnis zu den Ladepunkten im Bestand am letzten Tag des
-- Monats mal Zahl der Tage (neu hinzugekommene Feeds haben damit einen niedrigen Anteil).
-- Betreiber ohne Statusdaten bleiben mit leeren Werten stehen, damit der Rang nicht springt.
WITH
arten(ladepunktart) AS (VALUES ('Gesamt'), ('NLP'), ('SLP'), ('HPC')),
monate AS (SELECT DISTINCT monat, laufend, letzter_tag, n_tage FROM {{ ref('int_dash_monat_lp') }}),
rang AS (
    SELECT mo.monat, r.name AS betreiber, r.ladepunktart,
           min(r.rang) FILTER (WHERE r.kennzahl = 'Anzahl')       AS rang_anzahl,
           min(r.rang) FILTER (WHERE r.kennzahl = 'Ladeleistung') AS rang_leistung
    FROM monate mo
    JOIN {{ ref('dash_ladepunkt_rang') }} r
      ON r.datenstand = CASE WHEN mo.laufend THEN 'aktuell' ELSE strftime(strptime(mo.monat, '%Y-%m'), '%m-%Y') END
    WHERE r.gruppe = 'Betreiber' AND r.metrik = 'absolut' AND r.rang <= 10
    GROUP BY ALL
),
je_t AS (
    SELECT m.monat, coalesce(d.betreiber_name, 'ohne Angabe') AS betreiber, a.ladepunktart,
           sum(m.n_lv) AS n, sum(m.lp_tage) AS lp_tage
    FROM {{ ref('int_dash_monat_lp') }} m
    JOIN {{ ref('dim_ladepunkt') }} d USING (master_id)
    JOIN arten a ON a.ladepunktart = 'Gesamt' OR a.ladepunktart = {{ ladepunktart('d.max_power_kw') }}
    GROUP BY ALL
),
abdeckung AS (   -- Bestand am letzten Tag des Monats mal Zahl der Tage
    SELECT mo.monat, coalesce(d.betreiber_name, 'ohne Angabe') AS betreiber, a.ladepunktart,
           count(*) * any_value(mo.n_tage) AS soll
    FROM monate mo
    JOIN {{ ref('dim_ladepunkt') }} d
      ON CAST(timezone('{{ var("tz") }}', d.erstmals) AS DATE) <= mo.letzter_tag
     AND (d.entfernt IS NULL OR CAST(timezone('{{ var("tz") }}', d.entfernt) AS DATE) > mo.letzter_tag)
    JOIN arten a ON a.ladepunktart = 'Gesamt' OR a.ladepunktart = {{ ladepunktart('d.max_power_kw') }}
    GROUP BY ALL
),
je_v AS (
    SELECT monat, id AS betreiber, ladepunktart, dauer_median_min, dauer_mittel_min
    FROM {{ ref('int_dash_ladevorgang_monat') }}
    WHERE ebene = 'Betreiber'
)
SELECT rang.monat, monate.laufend, rang.betreiber, rang.ladepunktart, rang.rang_anzahl, rang.rang_leistung,
       je_t.n AS n_ladevorgaenge, je_t.lp_tage, je_t.n / nullif(je_t.lp_tage, 0) AS je_lp_tag,
       je_v.dauer_median_min, je_v.dauer_mittel_min,
       coalesce(100.0 * je_t.lp_tage / abdeckung.soll, 0) AS anteil_status_pct,
       {{ ladepunktart_sort('rang.ladepunktart') }} AS ladepunktart_sort
FROM rang
JOIN monate USING (monat)
LEFT JOIN je_t USING (monat, betreiber, ladepunktart)
LEFT JOIN je_v USING (monat, betreiber, ladepunktart)
LEFT JOIN abdeckung USING (monat, betreiber, ladepunktart)
