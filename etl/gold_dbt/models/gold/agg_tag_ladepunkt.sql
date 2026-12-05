-- je Tag (av_von..av_bis) und Angebotszeile: Ladevorgänge, Auslastung, Ausfall, Abdeckung.
-- Anteile beziehen sich auf die Zeit mit Status frei oder belegt; abdeckung_pct auf den Tag (laufender Tag: bis Stand).
-- *_6_18_s: dieselben Sekunden nur zwischen 6 und 18 Uhr (Europe/Berlin), Fenster fenster_6_18_s (laufender Tag: bis Stand).
{{ config(materialized='incremental', incremental_strategy='append', tags=['tagesweise'],
          pre_hook="{{ tage_loeschen('av') }}") }}
{%- set von, bis = var('av_von'), var('av_bis') %}
WITH t AS (SELECT datum, d1, epoch(least(d1, {{ stand() }}) - d0) AS tag_s,
                  greatest(0, epoch(least(w1, {{ stand() }}) - w0)) AS fenster_6_18_s
           FROM (SELECT CAST(x AS DATE) AS datum, timezone('{{ var("tz") }}', x) AS d0,
                        timezone('{{ var("tz") }}', x + INTERVAL 1 DAY) AS d1,
                        timezone('{{ var("tz") }}', x + INTERVAL 6 HOUR) AS w0,
                        timezone('{{ var("tz") }}', x + INTERVAL 18 HOUR) AS w1
                 FROM range(TIMESTAMP '{{ von }}', TIMESTAMP '{{ bis }}' + INTERVAL 1 DAY, INTERVAL 1 DAY) r(x))),
     i AS (SELECT datum, betreiber, point_id,
                  sum(dauer_s) FILTER (WHERE kategorie = 'frei') AS frei_s,
                  sum(dauer_s) FILTER (WHERE kategorie = 'belegt') AS belegt_s,
                  sum(dauer_s) FILTER (WHERE kategorie = 'ausser_betrieb') AS ausser_betrieb_s,
                  sum(dauer_s) FILTER (WHERE kategorie = 'unbekannt') AS unbekannt_s,
                  sum(dauer_s) FILTER (WHERE status IN {{ var('ladend') }}) AS ladend_s,
                  sum(dauer_s) AS erfasst_s, sum(luecke_s) AS luecke_s,
                  count(*) FILTER (WHERE von = seit) AS n_statuswechsel,
                  sum(s_6_18) FILTER (WHERE kategorie = 'frei') AS frei_6_18_s,
                  sum(s_6_18) FILTER (WHERE kategorie = 'belegt') AS belegt_6_18_s,
                  sum(s_6_18) FILTER (WHERE kategorie = 'ausser_betrieb') AS ausser_betrieb_6_18_s,
                  sum(s_6_18) FILTER (WHERE kategorie = 'unbekannt') AS unbekannt_6_18_s
           FROM (SELECT * RENAME (quelle AS betreiber),
                        -- Überschneidung des Abschnitts mit 6 bis 18 Uhr dieses Tages
                        greatest(0, epoch(least(bis, timezone('{{ var("tz") }}', CAST(datum AS TIMESTAMP) + INTERVAL 18 HOUR))
                                        - greatest(von, timezone('{{ var("tz") }}', CAST(datum AS TIMESTAMP) + INTERVAL 6 HOUR))))
                            AS s_6_18
                 FROM {{ ref('fct_status_intervall') }}
                 WHERE datum BETWEEN DATE '{{ von }}' AND DATE '{{ bis }}')
           GROUP BY ALL),
     l AS (SELECT datum, betreiber, point_id, count(*) FILTER (WHERE plausibel) AS n_ladevorgaenge,
                  count(*) FILTER (WHERE NOT plausibel) AS n_unplausibel,
                  avg(dauer_min) FILTER (WHERE plausibel) AS dauer_mittel_min,
                  median(dauer_min) FILTER (WHERE plausibel) AS dauer_median_min,
                  sum(dauer_min) FILTER (WHERE plausibel) / 60 AS ladezeit_h
           FROM (SELECT * RENAME (quelle AS betreiber) FROM {{ ref('fct_ladevorgang') }}
                 WHERE datum BETWEEN DATE '{{ von }}' AND DATE '{{ bis }}')
           GROUP BY ALL)
SELECT i.datum, z.master_id, coalesce(z.ist_statusquelle, false) AS ist_statusquelle,
       i.betreiber AS quelle, i.point_id, b.betreiber_id, b.betreiber_name,
       coalesce(k.ladepunkt_kategorie, 'unbekannt') AS ladepunkt_kategorie, k.current_type, k.zugang_hinweis,
       coalesce(l.n_ladevorgaenge, 0) AS n_ladevorgaenge, coalesce(l.n_unplausibel, 0) AS n_unplausibel,
       l.dauer_mittel_min, l.dauer_median_min, coalesce(l.ladezeit_h, 0) AS ladezeit_h,
       round(100 * coalesce(i.belegt_s, 0) / nullif(coalesce(i.frei_s, 0) + coalesce(i.belegt_s, 0), 0), 2) AS auslastung_pct,
       round(100 * coalesce(i.ladend_s, 0) / nullif(coalesce(i.frei_s, 0) + coalesce(i.belegt_s, 0), 0), 2) AS ladend_pct,
       round(coalesce(i.ausser_betrieb_s, 0) / 3600, 3) AS ausfall_h, round(coalesce(i.unbekannt_s, 0) / 3600, 3) AS unbekannt_h,
       round(100 * (i.erfasst_s - i.luecke_s) / t.tag_s, 2) AS abdeckung_pct,
       coalesce(i.frei_s, 0) AS frei_s, coalesce(i.belegt_s, 0) AS belegt_s, coalesce(i.ladend_s, 0) AS ladend_s,
       coalesce(i.ausser_betrieb_s, 0) AS ausser_betrieb_s, coalesce(i.unbekannt_s, 0) AS unbekannt_s,
       i.erfasst_s, i.luecke_s, t.tag_s, i.n_statuswechsel, t.d1 <= {{ stand() }} AS tag_abgeschlossen,
       coalesce(i.frei_6_18_s, 0) AS frei_6_18_s, coalesce(i.belegt_6_18_s, 0) AS belegt_6_18_s,
       coalesce(i.ausser_betrieb_6_18_s, 0) AS ausser_betrieb_6_18_s,
       coalesce(i.unbekannt_6_18_s, 0) AS unbekannt_6_18_s, t.fenster_6_18_s
FROM i JOIN t USING (datum)
LEFT JOIN l USING (datum, betreiber, point_id)
LEFT JOIN {{ ref('int_zuordnung') }} z USING (betreiber, point_id)
LEFT JOIN {{ ref('int_lp') }} k USING (betreiber, point_id)
LEFT JOIN {{ ref('int_bz') }} b USING (betreiber, point_id)
