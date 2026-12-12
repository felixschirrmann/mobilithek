-- Dashboard C – Karte je Monat: Ladevorgänge je Ladepunkt und Tag und Dauer je Ladevorgang je Gebiet (Deutschland,
-- Bundesland, Kreis) und Ladepunktart. Alle Ebenen fertig gerechnet, weil sich Mediane nicht zusammenfassen lassen.
-- Alle Gebiete, auch ohne Daten. bestand = Ø Ladepunkte mit Statusdaten je Tag (die Mindestgröße wendet die Seite an).
-- Ladepunkte ohne Region zählen nur in Deutschland. Anzahl mit heutiger Region, Dauer mit der Region bei der letzten
-- Rechnung des Monats (int_dash_ladevorgang_monat).
WITH
arten(ladepunktart) AS (VALUES ('Gesamt'), ('NLP'), ('SLP'), ('HPC')),
monate AS (SELECT DISTINCT monat, laufend, n_tage FROM {{ ref('int_dash_monat_lp') }}),
gebiete AS (
    SELECT 'Deutschland' AS ebene, 'DE' AS id, 'Deutschland' AS name
    UNION ALL
    SELECT DISTINCT 'Bundesland', left(nuts_id, 3), bundesland FROM {{ ref('stg_nuts') }}
    UNION ALL
    SELECT 'Kreis', nuts_id, kreis FROM {{ ref('stg_nuts') }}
),
je_t AS (
    SELECT m.monat, x.ebene, x.id, a.ladepunktart, sum(m.n_lv) AS n, sum(m.lp_tage) AS lp_tage
    FROM {{ ref('int_dash_monat_lp') }} m
    JOIN {{ ref('dim_ladepunkt') }} d USING (master_id)
    JOIN arten a ON a.ladepunktart = 'Gesamt' OR a.ladepunktart = {{ ladepunktart('d.max_power_kw') }},
    LATERAL (VALUES ('Deutschland', 'DE'), ('Bundesland', d.bundesland_id), ('Kreis', d.kreis_id)) AS x(ebene, id)
    WHERE m.lp_tage > 0
    GROUP BY ALL
),
je_v AS (
    SELECT monat, ebene, id, ladepunktart, dauer_median_min, dauer_mittel_min
    FROM {{ ref('int_dash_ladevorgang_monat') }}
    WHERE ebene <> 'Betreiber'
)
SELECT mo.monat, mo.laufend, g.ebene, g.id, g.name, a.ladepunktart,
       coalesce(je_t.n, 0) AS n_ladevorgaenge, coalesce(je_t.lp_tage, 0) AS lp_tage,
       coalesce(je_t.lp_tage, 0) / mo.n_tage AS bestand,
       je_t.n / je_t.lp_tage AS je_lp_tag, je_v.dauer_median_min, je_v.dauer_mittel_min,
       {{ ladepunktart_sort('a.ladepunktart') }} AS ladepunktart_sort
FROM monate mo
CROSS JOIN gebiete g
CROSS JOIN arten a
LEFT JOIN je_t USING (monat, ebene, id, ladepunktart)
LEFT JOIN je_v USING (monat, ebene, id, ladepunktart)
