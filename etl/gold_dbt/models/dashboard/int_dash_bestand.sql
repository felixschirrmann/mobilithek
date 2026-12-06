-- Dashboard A – Basis: Bestand an Ladepunkten je Datenstand (eine Zeile je Datenstand und Ladepunkt).
-- datenstand: 'aktuell' (gemeldet = true) und je abgeschlossenem Monat 'MM-JJJJ'
--             (Bestand am Monatsende; erscheint ab dem 1. des Folgemonats, jedes Mal neu gerechnet).
-- Leistung, Station, Standort, Betreiber und Kreis haben in Gold keine Historie: auch Monatsstände rechnen mit dem
-- heutigen Wert. Ladeleistung = max_power_kw_wirksam (Nennleistung, anteilig begrenzt auf die Gesamtleistung der Säule,
-- db/SCHEMA.md 4.12), für den KPI kw_station (Gesamtleistung der Säule wie gemeldet); die Ladepunktart richtet sich weiter nach der Nennleistung. Datenanbieter = Stammquelle des Ladepunkts (quelle), Anzeigename aus etl/ref/datenanbieter.csv.
WITH
dim AS (
    SELECT
        master_id, quelle, station_id, site_id, gemeldet, kreis_id,
        coalesce(betreiber_name, 'ohne Angabe')                   AS betreiber,
        {{ ladepunktart('max_power_kw') }}                        AS lpart,   -- Art nach Nennleistung
        max_power_kw_wirksam                                      AS kw,      -- bei geteilter Säulenleistung begrenzt
        max_power_kw_station                                      AS kw_station,  -- KPI: Gesamtleistung der Säule, wie gemeldet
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
)

SELECT
    t.datenstand, t.stichtag,
    -- Reihenfolge im Dashboard: aktuell zuerst, dann die Monate absteigend
    CASE WHEN t.datenstand = 'aktuell' THEN 0
         ELSE date_diff('month', t.stichtag, (SELECT heute FROM stand)) END AS datenstand_sort,
    timezone('{{ var("tz") }}', {{ stand() }}) AS stand,   -- Stand des Gold-Laufs, Ortszeit (für die Fußzeile)
    d.master_id, d.quelle, coalesce(a.datenanbieter, d.quelle) AS datenanbieter, d.station_id, d.site_id,
    d.betreiber, d.kreis_id, d.lpart, d.kw, d.kw_station
FROM stichtag t
JOIN dim d
  ON CASE WHEN t.datenstand = 'aktuell' THEN d.gemeldet
          ELSE d.von <= t.stichtag AND (d.bis IS NULL OR d.bis > t.stichtag) END
LEFT JOIN {{ ref('stg_datenanbieter') }} a USING (quelle)
