-- Dashboard A – Ladepunkte: Bestand, Anzahl und Ladeleistung je Ebene und Ladepunktart (dashboard/aufbau/specs_views.md, Abschnitt 2).
-- datenstand: 'aktuell' (gemeldet = true) und je abgeschlossenem Monat 'MM-JJJJ'
--             (Bestand am Monatsende; erscheint ab dem 1. des Folgemonats, jedes Mal neu gerechnet).
-- ebene: Ladepunkt, Ladestation (quelle + station_id), Ladestandort (quelle + site_id).
-- anzeige = 'KPI': drei Kennzahlen je Ebene (ladepunktart = Gesamt). Ladepunkte in Betrieb: dash_status.
-- anzeige = 'nach Ladepunktart': Wert je Ladepunktart; bei Ladestation und Ladestandort Mittel über alle Einheiten
--           (Einheiten ohne Ladepunkt der Art zählen mit 0, damit die Arten zusammen Gesamt bzw. 100 % ergeben).
-- Leistung, Station und Standort haben in Gold keine Historie: auch Monatsstände rechnen mit dem heutigen Wert.
WITH
dim AS (
    SELECT
        master_id, quelle, station_id, site_id, gemeldet,
        {{ ladepunktart('max_power_kw') }}                 AS lpart,
        CASE WHEN max_power_kw > 0 THEN max_power_kw END           AS kw,
        CAST(timezone('{{ var("tz") }}', erstmals) AS DATE)       AS von,
        CAST(timezone('{{ var("tz") }}', entfernt) AS DATE)       AS bis   -- leer = noch gemeldet
    FROM {{ ref('dim_ladepunkt') }}
),

-- Stichtage: aktueller Stand und jedes Monatsende vor dem Stand
stand AS (
    SELECT min(von) AS erster, CAST(timezone('{{ var("tz") }}', {{ stand() }}) AS DATE) AS heute
    FROM dim
),
stichtag AS (
    SELECT 'aktuell' AS datenstand, heute AS stichtag FROM stand
    UNION ALL
    SELECT strftime(m, '%m-%Y'), CAST(m + INTERVAL 1 MONTH - INTERVAL 1 DAY AS DATE)
    FROM stand, unnest(generate_series(CAST(date_trunc('month', erster) AS TIMESTAMP),
                                       CAST(date_trunc('month', heute) - INTERVAL 1 MONTH AS TIMESTAMP),
                                       INTERVAL 1 MONTH)) AS t(m)
),

-- Bestand je Stichtag
lp AS (
    SELECT t.datenstand, t.stichtag, d.master_id, d.quelle, d.station_id, d.site_id, d.lpart, d.kw
    FROM stichtag t
    JOIN dim d
      ON CASE WHEN t.datenstand = 'aktuell' THEN d.gemeldet
              ELSE d.von <= t.stichtag AND (d.bis IS NULL OR d.bis > t.stichtag) END
),

-- jeder Ladepunkt einmal je Ebene, mit der Einheit, zu der er gehört
je_ebene AS (
    SELECT datenstand, 'Ladepunkt'    AS ebene, master_id                  AS einheit, lpart, kw FROM lp
    UNION ALL
    SELECT datenstand, 'Ladestation',           quelle || '|' || station_id,           lpart, kw FROM lp
    UNION ALL
    SELECT datenstand, 'Ladestandort',          quelle || '|' || site_id,              lpart, kw FROM lp
),

-- je Einheit: Ladepunkte und Ladeleistung
einheit AS (
    SELECT datenstand, ebene, einheit, count(*) AS n, sum(kw) AS kw
    FROM je_ebene
    GROUP BY ALL
),

-- je Einheit und Ladepunktart, auch Arten, die in der Einheit fehlen (dann 0)
einheit_art AS (
    SELECT u.datenstand, u.ebene, u.einheit, a.lpart, u.n, u.kw,
           coalesce(x.n, 0)  AS n_x,
           coalesce(x.kw, 0) AS kw_x
    FROM einheit u
    CROSS JOIN (VALUES ('NLP'), ('SLP'), ('HPC'), ('unbekannt')) AS a(lpart)
    LEFT JOIN (SELECT datenstand, ebene, einheit, lpart, count(*) AS n, sum(kw) AS kw FROM je_ebene GROUP BY ALL) x
           USING (datenstand, ebene, einheit, lpart)
),

-- Visual „nach Ladepunktart“: Ebene Ladepunkt Summen und Anteile, sonst Mittel über die Einheiten.
-- Ladeleistung nur über Einheiten mit Leistungsangabe (kw > 0).
nach_art AS (
    SELECT
        datenstand, ebene, lpart AS ladepunktart,
        CASE WHEN ebene = 'Ladepunkt' THEN sum(n_x) ELSE avg(n_x) END              AS anzahl_abs,
        avg(100.0 * n_x / n)                                                       AS anzahl_pct,
        CASE WHEN ebene = 'Ladepunkt' THEN sum(kw_x)
             ELSE avg(kw_x) FILTER (WHERE kw > 0) END                              AS kw_abs,
        CASE WHEN ebene = 'Ladepunkt' THEN 100.0 * sum(kw_x) / sum(kw)
             ELSE avg(100.0 * kw_x / kw) FILTER (WHERE kw > 0) END                 AS kw_pct
    FROM einheit_art
    GROUP BY datenstand, ebene, lpart
    UNION ALL
    SELECT
        datenstand, ebene, 'Gesamt',
        CASE WHEN ebene = 'Ladepunkt' THEN sum(n) ELSE avg(n) END,
        100.0,
        CASE WHEN ebene = 'Ladepunkt' THEN sum(kw) ELSE avg(kw) FILTER (WHERE kw > 0) END,
        100.0
    FROM einheit
    GROUP BY datenstand, ebene
),

-- KPIs je Ebene
kpi AS (
    SELECT
        datenstand, ebene,
        count(*)                                     AS anzahl,
        sum(kw)                                      AS kw_summe,
        sum(kw) / count(*) FILTER (WHERE kw > 0)     AS kw_je_einheit
    FROM einheit
    GROUP BY datenstand, ebene
),

-- Langformat
lang AS (
    SELECT e.datenstand, 'nach Ladepunktart' AS anzeige, e.ebene, e.ladepunktart, v.*
    FROM nach_art e,
    LATERAL (VALUES
        ('Anzahl',       'absolut',  'Anzahl', CAST(e.anzahl_abs AS DOUBLE)),
        ('Anzahl',       'anteilig', '%',      e.anzahl_pct),
        ('Ladeleistung', 'absolut',  'kW',     e.kw_abs),
        ('Ladeleistung', 'anteilig', '%',      e.kw_pct)
    ) AS v(kennzahl, metrik, einheit, wert)
    WHERE NOT (e.ladepunktart = 'unbekannt' AND v.kennzahl = 'Ladeleistung')   -- ohne Leistungsangabe
    UNION ALL
    SELECT k.datenstand, 'KPI', k.ebene, 'Gesamt', v.*
    FROM kpi k,
    LATERAL (VALUES
        ('Anzahl',                  'absolut',  'Anzahl', CAST(k.anzahl AS DOUBLE)),
        ('Anzahl',                  'anteilig', '%',      100.0),
        ('Ladeleistung',            'absolut',  'kW',     k.kw_summe),
        ('Ladeleistung',            'anteilig', '%',      100.0),
        ('Ladeleistung je Einheit', 'absolut',  'kW',     k.kw_je_einheit),
        ('Ladeleistung je Einheit', 'anteilig', '%',      100.0)
    ) AS v(kennzahl, metrik, einheit, wert)
)

SELECT
    l.datenstand, t.stichtag, l.anzeige, l.ebene, l.ladepunktart, l.kennzahl, l.metrik, l.einheit, l.wert,
    -- Reihenfolge im Dashboard: aktuell zuerst, dann die Monate absteigend
    CASE WHEN l.datenstand = 'aktuell' THEN 0
         ELSE date_diff('month', t.stichtag, (SELECT heute FROM stand)) END AS datenstand_sort,
    CASE l.ebene WHEN 'Ladepunkt' THEN 1 WHEN 'Ladestation' THEN 2 WHEN 'Ladestandort' THEN 3 END AS ebene_sort,
    {{ ladepunktart_sort('l.ladepunktart') }} AS ladepunktart_sort
FROM lang l
JOIN stichtag t USING (datenstand)
