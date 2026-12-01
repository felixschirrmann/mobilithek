-- je Monat und Angebotszeile: Summen aus agg_tag_ladepunkt, Dauer-Kennzahlen aus fct_ladevorgang.
-- Neu gerechnet werden die Monate der Tage av_von..av_bis.
{{ config(materialized='incremental', incremental_strategy='append', tags=['tagesweise'],
          pre_hook="{{ monate_loeschen() }}") }}
{%- set m0, m1 = var('av_von')[:7], var('av_bis')[:7] %}
WITH t AS (SELECT strftime(datum, '%Y-%m') AS monat, betreiber, point_id, any_value(master_id) AS master_id,
                  bool_or(ist_statusquelle) AS ist_statusquelle,
                  arg_max(betreiber_id, datum) AS betreiber_id, arg_max(betreiber_name, datum) AS betreiber_name,
                  any_value(ladepunkt_kategorie) AS ladepunkt_kategorie, any_value(current_type) AS current_type,
                  any_value(zugang_hinweis) AS zugang_hinweis,
                  count(*) AS n_tage, sum(n_ladevorgaenge) AS n_ladevorgaenge, sum(n_unplausibel) AS n_unplausibel,
                  sum(ladezeit_h) AS ladezeit_h, sum(frei_s) AS frei_s, sum(belegt_s) AS belegt_s, sum(ladend_s) AS ladend_s,
                  sum(ausser_betrieb_s) AS ausser_betrieb_s, sum(unbekannt_s) AS unbekannt_s,
                  sum(erfasst_s) AS erfasst_s, sum(luecke_s) AS luecke_s, sum(tag_s) AS zeit_s
           FROM (SELECT * RENAME (quelle AS betreiber) FROM {{ ref('agg_tag_ladepunkt') }}
                 WHERE strftime(datum, '%Y-%m') BETWEEN '{{ m0 }}' AND '{{ m1 }}')
           GROUP BY ALL),
     l AS (SELECT strftime(datum, '%Y-%m') AS monat, quelle AS betreiber, point_id,
                  avg(dauer_min) AS dauer_mittel_min, median(dauer_min) AS dauer_median_min
           FROM {{ ref('fct_ladevorgang') }}
           WHERE plausibel AND strftime(datum, '%Y-%m') BETWEEN '{{ m0 }}' AND '{{ m1 }}'
           GROUP BY ALL)
SELECT t.monat, t.master_id, t.ist_statusquelle, t.betreiber AS quelle, t.point_id,
       t.betreiber_id, t.betreiber_name, t.ladepunkt_kategorie, t.current_type, t.zugang_hinweis, t.n_tage,
       t.n_ladevorgaenge, t.n_unplausibel, l.dauer_mittel_min, l.dauer_median_min, t.ladezeit_h,
       round(100 * t.belegt_s / nullif(t.frei_s + t.belegt_s, 0), 2) AS auslastung_pct,
       round(100 * t.ladend_s / nullif(t.frei_s + t.belegt_s, 0), 2) AS ladend_pct,
       round(t.ausser_betrieb_s / 3600, 2) AS ausfall_h, round(t.unbekannt_s / 3600, 2) AS unbekannt_h,
       round(100 * (t.erfasst_s - t.luecke_s) / t.zeit_s, 2) AS abdeckung_pct,
       t.frei_s, t.belegt_s, t.ladend_s, t.ausser_betrieb_s, t.unbekannt_s, t.erfasst_s, t.luecke_s, t.zeit_s
FROM t LEFT JOIN l USING (monat, betreiber, point_id)
