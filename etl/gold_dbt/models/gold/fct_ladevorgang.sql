-- Ladevorgänge mit Beginn an den Tagen av_von..av_bis: zusammenhängende Folge charging/occupied,
-- Unterbrechungen unter var('bruecke_s') überbrückt. Gelesen werden die Intervalle ab dem Vortag bis 2 Tage danach.
-- Plausibel, wenn abgeschlossen, Dauer zwischen min_s und max_s und keine Abruflücke; Preise zum Beginn.
{{ config(materialized='incremental', incremental_strategy='append', tags=['tagesweise'],
          pre_hook="{{ tage_loeschen('av') }}") }}
{%- set von, bis = var('av_von'), var('av_bis') %}
{%- set tz, ladend = var('tz'), var('ladend') %}
WITH pc AS (SELECT * RENAME (quelle AS betreiber) FROM {{ ref('fct_status_intervall') }}
            WHERE datum BETWEEN DATE '{{ von }}' - 1 AND DATE '{{ bis }}' + 2),
     iv AS (SELECT betreiber, point_id, seit, status, operation_status, min(von) AS von, max(bis) AS bis,
                   bool_or(offen) AS offen, sum(luecke_s) AS luecke_s, sum(dauer_s) AS dauer_s
            FROM pc GROUP BY ALL),
     a AS (SELECT *, status IN {{ ladend }} AS ladend,
                  lag(status IN {{ ladend }}) OVER w AS pl, lead(status IN {{ ladend }}) OVER w AS nl FROM iv
           WINDOW w AS (PARTITION BY betreiber, point_id ORDER BY von)),
     b AS (SELECT *, ladend OR (NOT offen AND dauer_s < {{ var('bruecke_s') }} AND coalesce(pl, false) AND coalesce(nl, false)) AS l
           FROM a),
     c AS (SELECT *, l AND NOT coalesce(lag(l) OVER w, false) AS start FROM b
           WINDOW w AS (PARTITION BY betreiber, point_id ORDER BY von)),
     d AS (SELECT *, sum(start::INT) OVER (PARTITION BY betreiber, point_id ORDER BY von) AS grp FROM c),
     s AS (SELECT betreiber, point_id, grp, arg_min(seit, von) AS beginn, max(bis) AS bis_max, bool_or(offen) AS offen,
                  sum(luecke_s) AS luecke_s, count(*) FILTER (WHERE NOT ladend) AS n_ueberbrueckt,
                  sum(dauer_s) FILTER (WHERE status = 'charging') AS charging_s,
                  sum(dauer_s) FILTER (WHERE status = 'occupied') AS occupied_s,
                  string_agg(DISTINCT status, ',' ORDER BY status) AS status_werte
           FROM d WHERE l GROUP BY ALL),
     lv AS MATERIALIZED (
        SELECT * FROM (
            SELECT CAST(timezone('{{ tz }}', greatest(s.beginn, ab.abostart)) AS DATE) AS datum,
                   s.betreiber, s.point_id, s.beginn, CASE WHEN NOT s.offen THEN s.bis_max END AS ende,
                   CASE WHEN NOT s.offen THEN round(epoch(s.bis_max - s.beginn) / 60, 2) END AS dauer_min,
                   s.offen AS laeuft, s.beginn < ab.abostart AS beginn_vor_abostart,
                   coalesce(s.charging_s, 0) AS charging_s, coalesce(s.occupied_s, 0) AS occupied_s, s.n_ueberbrueckt,
                   s.status_werte, s.luecke_s,
                   CASE WHEN s.offen AND epoch({{ stand() }} - s.beginn) > {{ var('max_s') }} THEN 'zu_lang'
                        WHEN s.offen THEN 'laeuft'
                        WHEN epoch(s.bis_max - s.beginn) < {{ var('min_s') }} THEN 'zu_kurz'
                        WHEN epoch(s.bis_max - s.beginn) > {{ var('max_s') }} THEN 'zu_lang'
                        WHEN s.luecke_s > 0 THEN 'luecke' END AS grund
            FROM s JOIN {{ ref('int_abo') }} ab USING (betreiber))
        WHERE datum BETWEEN DATE '{{ von }}' AND DATE '{{ bis }}'),
     pz_in AS MATERIALIZED (
        SELECT row_number() OVER () AS id, betreiber, point_id, beginn AS t,
               CAST(timezone('{{ tz }}', beginn) AS TIME) AS t_tag FROM lv),
     pz_out AS ({{ preise_zu('pz_in') }})
SELECT lv.datum, z.master_id, coalesce(z.ist_statusquelle, false) AS ist_statusquelle,
       coalesce(k.ladepunkt_kategorie, 'unbekannt') AS ladepunkt_kategorie, k.current_type, k.zugang_hinweis,
       lv.betreiber AS quelle, lv.point_id, k.betreiber_id, k.betreiber_name,
       lv.* EXCLUDE (datum, betreiber, point_id), lv.grund IS NULL AS plausibel,
       p.preis_quelle, p.kwh_preis, p.minuten_preis, p.blockier_preis, p.blockier_ab_min, p.blockier_bezug, p.grundpreis,
       p.tageszeitabhaengig
FROM lv JOIN pz_in i ON i.betreiber = lv.betreiber AND i.point_id = lv.point_id AND i.t = lv.beginn
LEFT JOIN pz_out p USING (id)
LEFT JOIN {{ ref('int_zuordnung') }} z ON z.betreiber = lv.betreiber AND z.point_id = lv.point_id
LEFT JOIN (SELECT l.betreiber, l.point_id, l.ladepunkt_kategorie, l.current_type, l.zugang_hinweis, b.betreiber_id, b.betreiber_name
           FROM {{ ref('int_lp') }} l LEFT JOIN {{ ref('int_bz') }} b USING (betreiber, point_id)) k
       ON k.betreiber = lv.betreiber AND k.point_id = lv.point_id
