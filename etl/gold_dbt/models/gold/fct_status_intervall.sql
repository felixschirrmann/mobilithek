-- Status je Angebotszeile von-bis, an Mitternacht (Europe/Berlin) geteilt; ein Block je Tag des Laufs (iv_von..iv_bis).
-- Jeder Tag beginnt mit dem letzten Zustand des Vortags (letztes = true; erster Tag: aus der Tabelle selbst).
-- Ladepunkte ohne Zustand vom Vortag: jüngste ältere Meldung, die seit dem Vortag abgerufen wurde.
-- Vor dem Abostart wird nichts gezählt; der letzte Abschnitt reicht bis Tagesende bzw. bis zum Stand (dann offen).
-- Meldungen mit Zeitstempel nach dem Stand (Uhr des Betreibers geht vor) zählen erst im nächsten Lauf.
{{ config(materialized='incremental', incremental_strategy='append', tags=['tagesweise'],
          pre_hook="{{ tage_loeschen('iv') }}") }}
{%- set tage = lauf_tage('iv') %}
{%- set leer_e = "SELECT NULL::VARCHAR betreiber, NULL::VARCHAR point_id, NULL::VARCHAR status, NULL::VARCHAR kategorie, "
                 ~ "NULL::VARCHAR operation_status, NULL::TIMESTAMPTZ lu, NULL::TIMESTAMPTZ fetched_utc WHERE false" %}
{%- set leer_c = "SELECT NULL::VARCHAR betreiber, NULL::VARCHAR point_id, NULL::VARCHAR status, NULL::VARCHAR kategorie, "
                 ~ "NULL::VARCHAR operation_status, NULL::TIMESTAMPTZ seit WHERE false" %}
WITH
{%- for d in tage %}
{%- set i = loop.index0 %}
{%- set d0 = tag_beginn(d) %}
{%- set d1 = tag_beginn(d + modules.datetime.timedelta(days=1)) %}
{%- set dateien = status_dateien(d) %}
e{{ i }} AS (
    {%- if dateien %}
    SELECT betreiber, point_id, status, status_kategorie AS kategorie, operation_status, last_updated AS lu, fetched_utc
    FROM read_parquet([{% for f in dateien %}'{{ f }}'{{ ", " if not loop.last }}{% endfor %}], union_by_name = true)
    {%- else %}
    {{ leer_e }}
    {%- endif %}),
c{{ i }} AS (
    {%- if i > 0 %}
    SELECT quelle AS betreiber, point_id, status, kategorie, operation_status, seit FROM o{{ i - 1 }} WHERE letztes
    {%- elif is_incremental() %}
    SELECT quelle AS betreiber, point_id, status, kategorie, operation_status, seit FROM {{ this }}
    WHERE datum = DATE '{{ d }}' - 1 AND letztes
    {%- else %}
    {{ leer_c }}
    {%- endif %}),
n{{ i }} AS (   -- erster bekannter Zustand von Ladepunkten, die bisher fehlten (Meldung mit älterem Zeitstempel)
    SELECT e.* FROM e{{ i }} e ANTI JOIN c{{ i }} USING (betreiber, point_id)
    WHERE e.lu < {{ d0 }} AND e.fetched_utc >= {{ d0 }} - INTERVAL 1 DAY AND e.fetched_utc < {{ d1 }}
    QUALIFY row_number() OVER (PARTITION BY betreiber, point_id ORDER BY lu DESC, fetched_utc DESC) = 1),
a{{ i }} AS (
    SELECT betreiber, point_id, status, kategorie, operation_status, seit, {{ d0 }} AS t FROM c{{ i }}
    UNION ALL SELECT betreiber, point_id, status, kategorie, operation_status, lu, {{ d0 }} FROM n{{ i }}
    UNION ALL SELECT DISTINCT betreiber, point_id, status, kategorie, operation_status, lu, lu FROM e{{ i }}
              WHERE lu >= {{ d0 }} AND lu < {{ d1 }} AND lu <= {{ stand() }}),  -- Betreiber-Uhr geht vor: nächster Lauf
j{{ i }} AS (
    SELECT a.*, greatest(a.t, ab.abostart) AS von FROM a{{ i }} a JOIN {{ ref('int_abo') }} ab USING (betreiber)
    WHERE ab.abostart IS NOT NULL
    QUALIFY row_number() OVER (PARTITION BY a.betreiber, a.point_id, von ORDER BY a.seit DESC) = 1),
p{{ i }} AS (
    SELECT *, coalesce(lead(von) OVER w, least({{ d1 }}, {{ stand() }})) AS bis, lead(von) OVER w IS NULL AS letztes
    FROM j{{ i }} WINDOW w AS (PARTITION BY betreiber, point_id ORDER BY von)),
l{{ i }} AS (
    SELECT p.betreiber, p.point_id, p.von, sum(epoch(least(p.bis, g.bis) - greatest(p.von, g.von))) AS luecke_s
    FROM p{{ i }} p JOIN {{ ref('fct_abruf_luecke') }} g ON g.quelle = p.betreiber AND g.von < p.bis AND g.bis > p.von
    GROUP BY ALL),
o{{ i }} AS MATERIALIZED (
    SELECT DATE '{{ d }}' AS datum, p.betreiber AS quelle, p.point_id, b.betreiber_id, b.betreiber_name,
           coalesce(k.ladepunkt_kategorie, 'unbekannt') AS ladepunkt_kategorie, k.zugang_hinweis,
           p.status, p.kategorie, p.operation_status,
           p.seit, p.von, p.bis, epoch(p.bis - p.von) AS dauer_s, coalesce(l.luecke_s, 0) AS luecke_s,
           p.letztes AND {{ d1 }} > {{ stand() }} AS offen, p.letztes
    FROM p{{ i }} p LEFT JOIN l{{ i }} l USING (betreiber, point_id, von)
    LEFT JOIN {{ ref('int_lp') }} k ON k.betreiber = p.betreiber AND k.point_id = p.point_id
    LEFT JOIN {{ ref('int_bz') }} b ON b.betreiber = p.betreiber AND b.point_id = p.point_id
    WHERE p.von < p.bis OR (p.letztes AND p.von <= p.bis)){{ "," if not loop.last }}
{%- endfor %}
{%- if tage %}
{%- for d in tage %}
SELECT * FROM o{{ loop.index0 }}{{ " UNION ALL" if not loop.last }}
{%- endfor %}
{%- else %}
x AS (SELECT 1) SELECT * FROM x   -- nur beim Parsen (ohne Laufvariablen)
{%- endif %}
