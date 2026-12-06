-- Dashboard A – Ladepunkte: Bestand, KPIs und Aufteilung nach Ladepunktart (dashboard/aufbau/specs_views.md, Abschnitt 2).
-- Rangliste Betreiber/Datenanbieter: dash_ladepunkt_rang, Karte je Kreis: dash_ladepunkt_kreis (gleiche Basis int_dash_bestand).
-- anzeige = 'KPI': je Filter Ladepunktart (Gesamt, NLP, SLP, HPC) Ladepunkte, Ladestationen, Ladestandorte,
--           Ladeleistung (wirksam, kw) und Ø Ladeleistung je Ladepunkt; anteilig = Anteil der Art am Gesamtwert
--           (Stationen/Standorte: mit mindestens einem Ladepunkt der Art, an allen). Ø Ladeleistung nur absolut.
--           'Ladeleistung stationsbasiert' (Summe kw_station = gemeldete Gesamtleistung der Säulen, ungeprüft) nur
--           absolut und immer für alle Ladepunkte: in jeder Zeile des Filters Ladepunktart derselbe Gesamtwert.
-- anzeige = 'nach Ladepunktart': Anzahl und Ladeleistung je Art (NLP, SLP, HPC, unbekannt) und Gesamt.
WITH lp AS (SELECT * FROM {{ ref('int_dash_bestand') }}),

-- Filter Ladepunktart: Gesamt und jede Art (ohne unbekannt)
art AS (
    SELECT lp.*, 'Gesamt' AS filter_art FROM lp
    UNION ALL
    SELECT lp.*, lpart FROM lp WHERE lpart <> 'unbekannt'
),

kpi AS (
    SELECT
        datenstand, filter_art,
        count(*)                                        AS ladepunkte,
        count(DISTINCT quelle || '|' || station_id)     AS ladestationen,
        count(DISTINCT quelle || '|' || site_id)        AS ladestandorte,
        sum(kw)                                         AS kw_summe,     -- wirksam (bei geteilter Säulenleistung begrenzt)
        sum(kw_station)                                 AS kw_station,   -- stationsbasiert, ohne Plausibilitätsprüfung
        avg(kw)                                         AS kw_je_lp      -- ohne Ladepunkte ohne Leistungsangabe
    FROM art
    GROUP BY datenstand, filter_art
),
kpi_lang AS (
    SELECT k.datenstand, 'KPI' AS anzeige, k.filter_art AS ladepunktart, v.*
    FROM kpi k
    JOIN kpi g ON g.datenstand = k.datenstand AND g.filter_art = 'Gesamt',
    LATERAL (VALUES
        ('Ladepunkte',               'absolut',  'Anzahl', CAST(k.ladepunkte AS DOUBLE)),
        ('Ladepunkte',               'anteilig', '%',      100.0 * k.ladepunkte / g.ladepunkte),
        ('Ladestationen',            'absolut',  'Anzahl', CAST(k.ladestationen AS DOUBLE)),
        ('Ladestationen',            'anteilig', '%',      100.0 * k.ladestationen / g.ladestationen),
        ('Ladestandorte',            'absolut',  'Anzahl', CAST(k.ladestandorte AS DOUBLE)),
        ('Ladestandorte',            'anteilig', '%',      100.0 * k.ladestandorte / g.ladestandorte),
        ('Ladeleistung',             'absolut',  'kW',     k.kw_summe),
        ('Ladeleistung',             'anteilig', '%',      100.0 * k.kw_summe / g.kw_summe),
        ('Ladeleistung je Ladepunkt', 'absolut', 'kW',     k.kw_je_lp),
        ('Ladeleistung stationsbasiert', 'absolut', 'kW',  g.kw_station)   -- Filter Ladepunktart wirkt nicht
    ) AS v(kennzahl, metrik, einheit, wert)
),

-- Ring „nach Ladepunktart“: alle Arten (auch unbekannt) und Gesamt
nach_art AS (
    SELECT datenstand, lpart AS ladepunktart, count(*) AS n, sum(kw) AS kw FROM lp GROUP BY ALL
    UNION ALL
    SELECT datenstand, 'Gesamt', count(*), sum(kw) FROM lp GROUP BY ALL
),
art_lang AS (
    SELECT a.datenstand, 'nach Ladepunktart' AS anzeige, a.ladepunktart, v.*
    FROM nach_art a
    JOIN nach_art g ON g.datenstand = a.datenstand AND g.ladepunktart = 'Gesamt',
    LATERAL (VALUES
        ('Anzahl',       'absolut',  'Anzahl', CAST(a.n AS DOUBLE)),
        ('Anzahl',       'anteilig', '%',      100.0 * a.n / g.n),
        ('Ladeleistung', 'absolut',  'kW',     a.kw),
        ('Ladeleistung', 'anteilig', '%',      100.0 * a.kw / g.kw)
    ) AS v(kennzahl, metrik, einheit, wert)
    WHERE NOT (a.ladepunktart = 'unbekannt' AND v.kennzahl = 'Ladeleistung')   -- ohne Leistungsangabe
)

SELECT
    l.datenstand, s.stichtag, l.anzeige, l.ladepunktart, l.kennzahl, l.metrik, l.einheit, l.wert,
    s.datenstand_sort, {{ ladepunktart_sort('l.ladepunktart') }} AS ladepunktart_sort, s.stand
FROM (SELECT * FROM kpi_lang UNION ALL SELECT * FROM art_lang) l
JOIN (SELECT DISTINCT datenstand, stichtag, datenstand_sort, stand FROM lp) s USING (datenstand)
