-- Dashboard B und C – Basis: eine Zeile je Monat und Ladepunkt mit Summen über die abgeschlossenen Tage des Monats
-- ab var('dashboard_ab') (laufender Monat bis gestern). Nur Summen und Zähler, Region, Betreiber und Ladepunktart
-- hängen die Dashboard-Modelle an (heutiger Wert aus dim_ladepunkt). Kein Export.
-- Inkrementell: abgeschlossene Monate werden einmal gerechnet, der laufende Monat und Monate ab var('neu_von')
-- (Tageswerte neu gerechnet) bei jedem Lauf neu (macros/dashboard.sql). Der Speicherbedarf wächst so je Monat
-- statt je Tag (#43).
-- B (Status, nur Tage im Bestand: erstmals <= Tag < entfernt): n = Ladepunkt-Tage im Bestand, fenster_s = Summe der
--   Tageslängen (23/25 h an Tagen mit Zeitumstellung); f/bl/ab = Sekunden frei/belegt/außer Betrieb, *6 = davon
--   6–18 Uhr; pf/pbl/pab = Summe der Tagesanteile an 24 h, *6 an 6–18 Uhr, *n an der Nacht (18–6 Uhr). Tage ohne
--   Statusdaten zählen mit 0 (ganz unbekannt).
-- C (Ladevorgänge, alle Tage mit Statusdaten): lp_tage = Ladepunkt-Tage mit Statusdaten, lp_tage_bestand = davon im
--   Bestand, n_lv = plausible Ladevorgänge; k0..k5 = Ladepunkt-Tage mit 0, 1, 2, 3–5, 6–10, mehr als 10 Ladevorgängen.
{{ config(materialized='incremental', incremental_strategy='append', pre_hook="{{ dash_monate_loeschen() }}") }}
{%- set tz = var('tz') %}
WITH
monate AS (SELECT * FROM ({{ dash_monate() }}) WHERE {{ dash_monate_neu() }}),
tage AS (
    SELECT CAST(x AS DATE) AS datum, m.monat,
           epoch(timezone('{{ tz }}', x + INTERVAL 1 DAY) - timezone('{{ tz }}', x)) AS tag_s
    FROM monate m, range(CAST(m.m0 AS TIMESTAMP), CAST(m.m1 AS TIMESTAMP) + INTERVAL 1 DAY, INTERVAL 1 DAY) r(x)
),
lp AS (
    SELECT master_id, CAST(timezone('{{ tz }}', erstmals) AS DATE) AS erst,
           CAST(timezone('{{ tz }}', entfernt) AS DATE) AS entf
    FROM {{ ref('dim_ladepunkt') }}
),
-- Bestand: im Monat von..bis (Tag im Bestand, wenn erst <= Tag < entf)
bestand AS (
    SELECT m.monat, l.master_id, greatest(m.m0, l.erst) AS von, least(m.m1, coalesce(l.entf - 1, m.m1)) AS bis
    FROM monate m JOIN lp l ON l.erst <= m.m1 AND (l.entf IS NULL OR l.entf > m.m0)
),
bestand_n AS (
    SELECT b.monat, b.master_id, datediff('day', b.von, b.bis) + 1 AS n,
           86400.0 * (datediff('day', b.von, b.bis) + 1) + coalesce(sum(t.tag_s - 86400), 0) AS fenster_s
    FROM bestand b
    LEFT JOIN (SELECT datum, tag_s FROM tage WHERE tag_s <> 86400) t ON t.datum BETWEEN b.von AND b.bis
    GROUP BY b.monat, b.master_id, b.von, b.bis
),
s AS (
    SELECT t.monat, a.master_id, t.tag_s, a.n_ladevorgaenge AS n_lv,
           coalesce(a.frei_s, 0) AS f, coalesce(a.belegt_s, 0) AS bl, coalesce(a.ausser_betrieb_s, 0) AS ab,
           coalesce(a.frei_6_18_s, 0) AS f6, coalesce(a.belegt_6_18_s, 0) AS bl6,
           coalesce(a.ausser_betrieb_6_18_s, 0) AS ab6,
           l.erst <= a.datum AND (l.entf IS NULL OR l.entf > a.datum) AS im_bestand
    FROM {{ ref('agg_tag_ladepunkt') }} a
    JOIN tage t USING (datum)
    JOIN lp l USING (master_id)
    WHERE a.ist_statusquelle AND a.tag_abgeschlossen
),
st AS (
    SELECT monat, master_id,
           sum(f) FILTER (WHERE im_bestand) AS f, sum(bl) FILTER (WHERE im_bestand) AS bl,
           sum(ab) FILTER (WHERE im_bestand) AS ab,
           sum(f6) FILTER (WHERE im_bestand) AS f6, sum(bl6) FILTER (WHERE im_bestand) AS bl6,
           sum(ab6) FILTER (WHERE im_bestand) AS ab6,
           sum(f / tag_s) FILTER (WHERE im_bestand) AS pf, sum(bl / tag_s) FILTER (WHERE im_bestand) AS pbl,
           sum(ab / tag_s) FILTER (WHERE im_bestand) AS pab,
           sum(f6 / 43200) FILTER (WHERE im_bestand) AS pf6, sum(bl6 / 43200) FILTER (WHERE im_bestand) AS pbl6,
           sum(ab6 / 43200) FILTER (WHERE im_bestand) AS pab6,
           sum((f - f6) / (tag_s - 43200)) FILTER (WHERE im_bestand) AS pfn,
           sum((bl - bl6) / (tag_s - 43200)) FILTER (WHERE im_bestand) AS pbln,
           sum((ab - ab6) / (tag_s - 43200)) FILTER (WHERE im_bestand) AS pabn,
           count(*) AS lp_tage, count(*) FILTER (WHERE im_bestand) AS lp_tage_bestand, sum(n_lv) AS n_lv,
           count(*) FILTER (WHERE n_lv = 0) AS k0, count(*) FILTER (WHERE n_lv = 1) AS k1,
           count(*) FILTER (WHERE n_lv = 2) AS k2, count(*) FILTER (WHERE n_lv BETWEEN 3 AND 5) AS k3,
           count(*) FILTER (WHERE n_lv BETWEEN 6 AND 10) AS k4, count(*) FILTER (WHERE n_lv > 10) AS k5
    FROM s
    GROUP BY monat, master_id
)
SELECT monat, m.laufend, m.m0 AS erster_tag, m.m1 AS letzter_tag, m.n_tage, master_id,
       coalesce(b.n, 0) AS n, coalesce(b.fenster_s, 0) AS fenster_s,
       coalesce(st.f, 0) AS f, coalesce(st.bl, 0) AS bl, coalesce(st.ab, 0) AS ab,
       coalesce(st.f6, 0) AS f6, coalesce(st.bl6, 0) AS bl6, coalesce(st.ab6, 0) AS ab6,
       coalesce(st.pf, 0) AS pf, coalesce(st.pbl, 0) AS pbl, coalesce(st.pab, 0) AS pab,
       coalesce(st.pf6, 0) AS pf6, coalesce(st.pbl6, 0) AS pbl6, coalesce(st.pab6, 0) AS pab6,
       coalesce(st.pfn, 0) AS pfn, coalesce(st.pbln, 0) AS pbln, coalesce(st.pabn, 0) AS pabn,
       coalesce(st.lp_tage, 0) AS lp_tage, coalesce(st.lp_tage_bestand, 0) AS lp_tage_bestand,
       coalesce(st.n_lv, 0) AS n_lv,
       coalesce(st.k0, 0) AS k0, coalesce(st.k1, 0) AS k1, coalesce(st.k2, 0) AS k2,
       coalesce(st.k3, 0) AS k3, coalesce(st.k4, 0) AS k4, coalesce(st.k5, 0) AS k5
FROM bestand_n b
FULL JOIN st USING (monat, master_id)
JOIN monate m USING (monat)
