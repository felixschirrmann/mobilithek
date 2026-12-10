-- Dashboard C – Werte je Ladepunktart (Gesamt, NLP, SLP, HPC) und Verteilung nach Klassen, Zeitraum Gesamt.
-- anzeige 'Wert': Ladevorgänge als Anzahl, Anteil an allen (%) und je Ladepunkt und Tag (Tage ohne Ladevorgang zählen);
--   Ladevorgangsdauer als Median und Mittel in Minuten je Ladevorgang.
-- anzeige 'Verteilung': Ladepunkt-Tage nach Anzahl Ladevorgänge bzw. Ladevorgänge nach Dauer, absolut und anteilig.
-- 'Gesamt' enthält auch Ladepunkte ohne Leistungsangabe (Ladepunktart unbekannt).
WITH
arten(ladepunktart) AS (VALUES ('Gesamt'), ('NLP'), ('SLP'), ('HPC')),
t AS (SELECT t.*, a.ladepunktart FROM {{ ref('int_dash_ladetag') }} t
      JOIN arten a ON a.ladepunktart = 'Gesamt' OR a.ladepunktart = t.lpart),
v AS (SELECT v.dauer_min, a.ladepunktart FROM {{ ref('int_dash_ladevorgang') }} v
      JOIN arten a ON a.ladepunktart = 'Gesamt' OR a.ladepunktart = v.lpart),
je_t AS (SELECT ladepunktart, sum(n) AS n, count(*) AS lp_tage FROM t GROUP BY ladepunktart),
je_v AS (SELECT ladepunktart, median(dauer_min) AS med, avg(dauer_min) AS mittel FROM v GROUP BY ladepunktart),
werte AS (
    SELECT 'Ladevorgänge' AS kennzahl, ladepunktart, x.masz, x.wert
    FROM je_t,
    LATERAL (VALUES ('Anzahl', CAST(n AS DOUBLE)),
                    ('Anteil', 100.0 * n / (SELECT n FROM je_t WHERE ladepunktart = 'Gesamt')),
                    ('je Ladepunkt und Tag', n / lp_tage)) AS x(masz, wert)
    UNION ALL
    SELECT 'Ladevorgangsdauer', ladepunktart, x.masz, x.wert
    FROM je_v, LATERAL (VALUES ('Median', med), ('Mittel', mittel)) AS x(masz, wert)
),
-- Klassen: von <= Wert < bis
klassen(kennzahl, klasse, klasse_sort, von, bis) AS (VALUES
    ('Ladevorgänge', '0', 1, 0, 1), ('Ladevorgänge', '1', 2, 1, 2), ('Ladevorgänge', '2', 3, 2, 3),
    ('Ladevorgänge', '3–5', 4, 3, 6), ('Ladevorgänge', '6–10', 5, 6, 11), ('Ladevorgänge', 'mehr als 10', 6, 11, 1e9),
    ('Ladevorgangsdauer', 'unter 15 min', 1, 0, 15), ('Ladevorgangsdauer', '15–30 min', 2, 15, 30),
    ('Ladevorgangsdauer', '30–60 min', 3, 30, 60), ('Ladevorgangsdauer', '1–2 h', 4, 60, 120),
    ('Ladevorgangsdauer', '2–4 h', 5, 120, 240), ('Ladevorgangsdauer', '4–8 h', 6, 240, 480),
    ('Ladevorgangsdauer', '8–12 h', 7, 480, 720), ('Ladevorgangsdauer', '12–24 h', 8, 720, 1440),
    ('Ladevorgangsdauer', 'über 24 h', 9, 1440, 1e9)),
einzel AS (
    SELECT 'Ladevorgänge' AS kennzahl, ladepunktart, CAST(n AS DOUBLE) AS x, count(*) AS anzahl FROM t GROUP BY ALL
    UNION ALL
    SELECT 'Ladevorgangsdauer', ladepunktart, dauer_min, count(*) FROM v GROUP BY ALL
),
verteilung AS (
    SELECT k.kennzahl, a.ladepunktart, k.klasse, k.klasse_sort, coalesce(sum(e.anzahl), 0) AS n
    FROM klassen k CROSS JOIN arten a
    LEFT JOIN einzel e ON e.kennzahl = k.kennzahl AND e.ladepunktart = a.ladepunktart AND e.x >= k.von AND e.x < k.bis
    GROUP BY ALL
),
lang AS (
    SELECT 'Wert' AS anzeige, kennzahl, ladepunktart, masz, CAST(NULL AS VARCHAR) AS klasse,
           CAST(NULL AS INTEGER) AS klasse_sort, wert
    FROM werte
    UNION ALL
    SELECT 'Verteilung', kennzahl, ladepunktart, x.masz, klasse, klasse_sort, x.wert
    FROM (SELECT *, sum(n) OVER (PARTITION BY kennzahl, ladepunktart) AS ganzes FROM verteilung),
    LATERAL (VALUES ('absolut', CAST(n AS DOUBLE)), ('anteilig', 100.0 * n / ganzes)) AS x(masz, wert)
),
zeit AS (SELECT min(datum) AS erster_tag, max(datum) AS letzter_tag FROM {{ ref('int_dash_ladetag') }})
SELECT lang.*, {{ ladepunktart_sort('lang.ladepunktart') }} AS ladepunktart_sort,
       zeit.erster_tag, zeit.letzter_tag, timezone('{{ var("tz") }}', {{ stand() }}) AS stand   -- Ortszeit
FROM lang CROSS JOIN zeit
