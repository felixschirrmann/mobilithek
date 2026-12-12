-- Dashboard C – Werte je Monat und Ladepunktart (Gesamt, NLP, SLP, HPC) und Verteilung nach Klassen
-- (laufender Monat bis gestern).
-- anzeige 'Wert': Ladevorgänge als Anzahl, Anteil an allen (%) und je Ladepunkt und Tag (Tage ohne Ladevorgang zählen);
--   Ladevorgangsdauer als Median und Mittel in Minuten je Ladevorgang.
-- anzeige 'Verteilung': Ladepunkt-Tage nach Anzahl Ladevorgänge bzw. Ladevorgänge nach Dauer, absolut und anteilig.
-- 'Gesamt' enthält auch Ladepunkte ohne Leistungsangabe (Ladepunktart unbekannt).
-- Basis: int_dash_monat_lp (Anzahl, je Ladepunkt und Monat) und int_dash_ladevorgang_monat (Dauer), #43.
WITH
arten(ladepunktart) AS (VALUES ('Gesamt'), ('NLP'), ('SLP'), ('HPC')),
monate AS (SELECT DISTINCT monat, laufend, erster_tag, letzter_tag FROM {{ ref('int_dash_monat_lp') }}),
t AS (
    SELECT m.monat, a.ladepunktart, sum(m.n_lv) AS n, sum(m.lp_tage) AS lp_tage,
           sum(k0) AS k0, sum(k1) AS k1, sum(k2) AS k2, sum(k3) AS k3, sum(k4) AS k4, sum(k5) AS k5
    FROM {{ ref('int_dash_monat_lp') }} m
    JOIN {{ ref('dim_ladepunkt') }} d USING (master_id)
    JOIN arten a ON a.ladepunktart = 'Gesamt' OR a.ladepunktart = {{ ladepunktart('d.max_power_kw') }}
    WHERE m.lp_tage > 0
    GROUP BY ALL
),
v AS (
    SELECT * FROM {{ ref('int_dash_ladevorgang_monat') }}
    WHERE ebene = 'Deutschland' AND ladepunktart IN (SELECT ladepunktart FROM arten)
),
werte AS (
    SELECT t.monat, 'Ladevorgänge' AS kennzahl, t.ladepunktart, x.masz, x.wert
    FROM t,
    LATERAL (VALUES ('Anzahl', CAST(t.n AS DOUBLE)),
                    ('Anteil', 100.0 * t.n / (SELECT g.n FROM t g WHERE g.monat = t.monat AND g.ladepunktart = 'Gesamt')),
                    ('je Ladepunkt und Tag', t.n / t.lp_tage)) AS x(masz, wert)
    UNION ALL
    SELECT monat, 'Ladevorgangsdauer', ladepunktart, x.masz, x.wert
    FROM v, LATERAL (VALUES ('Median', dauer_median_min), ('Mittel', dauer_mittel_min)) AS x(masz, wert)
),
verteilung AS (
    SELECT t.monat, 'Ladevorgänge' AS kennzahl, t.ladepunktart, x.*
    FROM t,
    LATERAL (VALUES ('0', 1, t.k0), ('1', 2, t.k1), ('2', 3, t.k2), ('3–5', 4, t.k3), ('6–10', 5, t.k4),
                    ('mehr als 10', 6, t.k5)) AS x(klasse, klasse_sort, n)
    UNION ALL
    SELECT v.monat, 'Ladevorgangsdauer', v.ladepunktart, x.*
    FROM v,
    LATERAL (VALUES ('unter 15 min', 1, v.d1), ('15–30 min', 2, v.d2), ('30–60 min', 3, v.d3), ('1–2 h', 4, v.d4),
                    ('2–4 h', 5, v.d5), ('4–8 h', 6, v.d6), ('8–12 h', 7, v.d7), ('12–24 h', 8, v.d8),
                    ('über 24 h', 9, v.d9)) AS x(klasse, klasse_sort, n)
),
lang AS (
    SELECT monat, 'Wert' AS anzeige, kennzahl, ladepunktart, masz, CAST(NULL AS VARCHAR) AS klasse,
           CAST(NULL AS INTEGER) AS klasse_sort, wert
    FROM werte
    UNION ALL
    SELECT monat, 'Verteilung', kennzahl, ladepunktart, x.masz, klasse, klasse_sort, x.wert
    FROM (SELECT *, sum(n) OVER (PARTITION BY monat, kennzahl, ladepunktart) AS ganzes FROM verteilung),
    LATERAL (VALUES ('absolut', CAST(n AS DOUBLE)), ('anteilig', 100.0 * n / ganzes)) AS x(masz, wert)
)
SELECT lang.*, monate.laufend, {{ ladepunktart_sort('lang.ladepunktart') }} AS ladepunktart_sort,
       monate.erster_tag, monate.letzter_tag, timezone('{{ var("tz") }}', {{ stand() }}) AS stand   -- Ortszeit
FROM lang JOIN monate USING (monat)
