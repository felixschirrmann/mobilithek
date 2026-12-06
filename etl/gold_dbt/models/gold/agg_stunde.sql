-- je Tag (av_von..av_bis), Stunde (Europe/Berlin), Ladepunkt-Kategorie und Zugangshinweis: Sekunden je Statuskategorie
-- aller Statusquellen (ohne Dubletten). Grundlage für Tagesverläufe (Dashboard B, dash_status_stunde).
-- Kategorie und Zugangshinweis aus der Stammquelle (int_master), wie in dim_ladepunkt.
-- Abschnitte aus fct_status_intervall werden an vollen Stunden geteilt; der laufende Tag reicht bis zum Stand.
-- Zeitumstellung: Die Stunde 2 fehlt im Frühjahr und kommt im Herbst doppelt vor (dann zwei Zeilen, stunde_beginn
-- unterscheidet sie).
{{ config(materialized='incremental', incremental_strategy='append', tags=['tagesweise'],
          pre_hook="{{ tage_loeschen('av') }}") }}
{%- set von, bis = var('av_von'), var('av_bis') %}
WITH iv AS (
    SELECT i.datum, i.quelle, i.point_id, i.kategorie, i.von, i.bis, m.ladepunkt_kategorie, m.zugang_hinweis
    FROM {{ ref('fct_status_intervall') }} i
    JOIN {{ ref('int_zuordnung') }} z ON z.betreiber = i.quelle AND z.point_id = i.point_id AND z.ist_statusquelle
    JOIN {{ ref('int_master') }} m USING (master_id)
    WHERE i.datum BETWEEN DATE '{{ von }}' AND DATE '{{ bis }}' AND i.bis > i.von
),
-- je Abschnitt die Stunden, die er berührt (volle Stunden in UTC = volle Stunden in Ortszeit)
h AS (
    SELECT iv.*, h0, h0 + INTERVAL 1 HOUR AS h1
    FROM iv, unnest(range(date_trunc('hour', iv.von), iv.bis, INTERVAL 1 HOUR)) AS t(h0)
),
s AS (
    SELECT datum, h0 AS stunde_beginn, coalesce(ladepunkt_kategorie, 'unbekannt') AS ladepunkt_kategorie, zugang_hinweis,
           count(DISTINCT (quelle, point_id)) AS n_ladepunkte,
           sum(epoch(least(bis, h1) - greatest(von, h0))) FILTER (WHERE kategorie = 'frei') AS frei_s,
           sum(epoch(least(bis, h1) - greatest(von, h0))) FILTER (WHERE kategorie = 'belegt') AS belegt_s,
           sum(epoch(least(bis, h1) - greatest(von, h0))) FILTER (WHERE kategorie = 'ausser_betrieb') AS ausser_betrieb_s,
           sum(epoch(least(bis, h1) - greatest(von, h0))) FILTER (WHERE kategorie = 'unbekannt') AS unbekannt_s,
           sum(epoch(least(bis, h1) - greatest(von, h0))) AS erfasst_s
    FROM h
    GROUP BY ALL
)
SELECT datum, stunde_beginn, CAST(hour(timezone('{{ var("tz") }}', stunde_beginn)) AS INTEGER) AS stunde,
       ladepunkt_kategorie, zugang_hinweis, n_ladepunkte,
       coalesce(frei_s, 0) AS frei_s, coalesce(belegt_s, 0) AS belegt_s,
       coalesce(ausser_betrieb_s, 0) AS ausser_betrieb_s, coalesce(unbekannt_s, 0) AS unbekannt_s, erfasst_s,
       epoch(least(stunde_beginn + INTERVAL 1 HOUR, {{ stand() }}) - stunde_beginn) AS stunde_s,
       stunde_beginn + INTERVAL 1 HOUR <= {{ stand() }} AS stunde_abgeschlossen,
       timezone('{{ var("tz") }}', CAST(datum AS TIMESTAMP) + INTERVAL 1 DAY) <= {{ stand() }} AS tag_abgeschlossen
FROM s
