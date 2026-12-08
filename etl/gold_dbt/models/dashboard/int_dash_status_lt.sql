-- Dashboard B – Basis: eine Zeile je Ladepunkt-Tag und Tageszeit mit Fenster und Sekunden je Status (f, bl, ab);
-- Regeln siehe dash_status. Gemeinsame Grundlage von dash_status und dash_status_gruppe. Region und Betreiber ohne
-- Historie (heutiger Wert aus dim_ladepunkt). Ephemeral: wird als CTE eingesetzt, nicht gespeichert.
{{ config(materialized='ephemeral') }}
WITH tage AS (
    SELECT CAST(x AS DATE) AS datum,
           epoch(timezone('{{ var("tz") }}', x + INTERVAL 1 DAY) - timezone('{{ var("tz") }}', x)) AS tag_s
    FROM range(TIMESTAMP '{{ var("dashboard_ab") }}',
               CAST(CAST(timezone('{{ var("tz") }}', {{ stand() }}) AS DATE) AS TIMESTAMP),   -- ohne laufenden Tag
               INTERVAL 1 DAY) r(x)
),
bestand AS (
    SELECT t.datum, t.tag_s, d.master_id, {{ ladepunktart('d.max_power_kw') }} AS lpart,
           coalesce(d.bundesland_id, 'ohne Angabe') AS bundesland_id, coalesce(d.bundesland, 'ohne Angabe') AS bundesland,
           coalesce(d.kreis_id, 'ohne Angabe') AS kreis_id, coalesce(d.kreis, 'ohne Angabe') AS kreis,
           coalesce(d.betreiber_name, 'ohne Angabe') AS betreiber
    FROM tage t
    JOIN {{ ref('dim_ladepunkt') }} d
      ON CAST(timezone('{{ var("tz") }}', d.erstmals) AS DATE) <= t.datum
     AND (d.entfernt IS NULL OR CAST(timezone('{{ var("tz") }}', d.entfernt) AS DATE) > t.datum)
),
s AS (
    SELECT datum, master_id, frei_s, belegt_s, ausser_betrieb_s,
           frei_6_18_s, belegt_6_18_s, ausser_betrieb_6_18_s
    FROM {{ ref('agg_tag_ladepunkt') }}
    WHERE ist_statusquelle AND tag_abgeschlossen AND datum >= DATE '{{ var("dashboard_ab") }}'
),
-- je Ladepunkt-Tag und Tageszeit: Fenster und Sekunden je Status
lt AS (
    SELECT b.datum, b.lpart, b.bundesland_id, b.bundesland, b.kreis_id, b.kreis, b.betreiber, '24 h' AS tageszeit, b.tag_s AS fenster,
           coalesce(s.frei_s, 0) AS f, coalesce(s.belegt_s, 0) AS bl, coalesce(s.ausser_betrieb_s, 0) AS ab
    FROM bestand b LEFT JOIN s USING (datum, master_id)
    UNION ALL
    SELECT b.datum, b.lpart, b.bundesland_id, b.bundesland, b.kreis_id, b.kreis, b.betreiber, 'Tag (6–18 Uhr)', 43200,
           coalesce(s.frei_6_18_s, 0), coalesce(s.belegt_6_18_s, 0), coalesce(s.ausser_betrieb_6_18_s, 0)
    FROM bestand b LEFT JOIN s USING (datum, master_id)
    UNION ALL
    SELECT b.datum, b.lpart, b.bundesland_id, b.bundesland, b.kreis_id, b.kreis, b.betreiber, 'Nacht (18–6 Uhr)', b.tag_s - 43200,
           coalesce(s.frei_s - s.frei_6_18_s, 0), coalesce(s.belegt_s - s.belegt_6_18_s, 0),
           coalesce(s.ausser_betrieb_s - s.ausser_betrieb_6_18_s, 0)
    FROM bestand b LEFT JOIN s USING (datum, master_id)
)
SELECT * FROM lt
