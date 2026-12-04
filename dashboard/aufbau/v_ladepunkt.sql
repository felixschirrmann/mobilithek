-- A – Ladepunkte (v_ladepunkt), Spezifikation: dashboard/aufbau/spezifikation_views.md, Abschnitt 2
--
-- Bestand an Ladepunkten: Anzahl und Ladeleistung,
-- je Tag seit Beginn (zeitraum = 'Tag') und aktueller Stand (zeitraum = 'Gesamt').
-- Ladepunktart: NLP (bis 22 kW), SLP (über 22 bis 149 kW), HPC (ab 150 kW), Gesamt.
-- Ladepunkte ohne Leistungsangabe zählen nur in Gesamt.
-- __GOLD__ ersetzt das Skript, das die View anlegt, durch den absoluten Pfad zu db/3_gold.

CREATE OR REPLACE VIEW v_ladepunkt AS
WITH
lp AS (
    SELECT
        master_id,
        CASE
            WHEN max_power_kw IS NULL OR max_power_kw <= 0 THEN NULL      -- ohne Leistungsangabe
            WHEN max_power_kw <= 22  THEN 'NLP'
            WHEN max_power_kw < 150  THEN 'SLP'
            ELSE 'HPC' END                                AS lpart,
        CASE WHEN max_power_kw > 0 THEN max_power_kw END  AS kw,
        aktiv,
        CAST(timezone('Europe/Berlin', erstmals) AS DATE) AS von,
        CAST(timezone('Europe/Berlin', entfernt) AS DATE) AS bis,    -- leer = noch im Bestand
        status_seit
    FROM read_parquet('__GOLD__/dim_ladepunkt.parquet')
),

-- Tage vom ersten Auftreten bis zum Stand (letzte Statusmeldung, Zu- oder Abgang)
tage AS (
    SELECT CAST(unnest(generate_series(CAST(erster AS TIMESTAMP), CAST(letzter AS TIMESTAMP), INTERVAL 1 DAY)) AS DATE) AS datum
    FROM (
        SELECT
            min(von) AS erster,
            greatest(max(von), max(bis), CAST(timezone('Europe/Berlin', max(status_seit)) AS DATE)) AS letzter
        FROM lp
    )
),

-- Bestand je Tag und aktueller Bestand
bestand AS (
    SELECT 'Tag' AS zeitraum, t.datum, l.*
    FROM tage t
    JOIN lp l ON l.von <= t.datum AND (l.bis IS NULL OR l.bis > t.datum)
    UNION ALL
    SELECT 'Gesamt', NULL, l.*
    FROM lp l
    WHERE l.aktiv
),

-- je Ladepunktart und Gesamt
je_art AS (
    SELECT
        zeitraum, datum,
        CASE WHEN grouping(lpart) = 1 THEN 'Gesamt' ELSE lpart END AS ladepunktart,
        count(*)       AS anzahl,
        sum(kw)        AS kw_summe,
        avg(kw)        AS kw_mittel,
        median(kw)     AS kw_median
    FROM bestand
    GROUP BY GROUPING SETS ((zeitraum, datum, lpart), (zeitraum, datum))
    HAVING grouping(lpart) = 1 OR lpart IS NOT NULL     -- ohne Leistungsangabe: keine eigene Zeile
),
mit_anteil AS (
    SELECT
        e.*,
        100.0 * e.anzahl   / g.anzahl   AS anzahl_pct,
        100.0 * e.kw_summe / g.kw_summe AS kw_pct
    FROM je_art e
    JOIN je_art g
      ON g.ladepunktart = 'Gesamt' AND g.zeitraum = e.zeitraum AND g.datum IS NOT DISTINCT FROM e.datum
),

-- Langformat
lang AS (
    SELECT e.zeitraum, e.datum, e.ladepunktart, v.*
    FROM mit_anteil e,
    LATERAL (VALUES
        ('Anzahl',       'absolut',  'Summe',                'Anzahl', CAST(e.anzahl AS DOUBLE)),
        ('Anzahl',       'anteilig', 'Summe',                '%',      e.anzahl_pct),
        ('Ladeleistung', 'absolut',  'Summe',                'kW',     e.kw_summe),
        ('Ladeleistung', 'anteilig', 'Summe',                '%',      e.kw_pct),
        ('Ladeleistung', 'absolut',  'Mittel je Ladepunkt',  'kW',     e.kw_mittel),
        ('Ladeleistung', 'absolut',  'Median je Ladepunkt',  'kW',     e.kw_median)
    ) AS v(kennzahl, metrik, statistik, einheit, wert)
)

SELECT
    zeitraum, datum, ladepunktart, kennzahl, metrik, statistik, einheit, wert,
    -- Reihenfolge der Ladepunktart im Dashboard
    CASE ladepunktart
        WHEN 'Gesamt' THEN 0
        WHEN 'NLP'    THEN 1
        WHEN 'SLP'    THEN 2
        WHEN 'HPC'    THEN 3
    END AS ladepunktart_sort
FROM lang;
