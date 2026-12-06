-- Dashboard B – Status: Zeit je Statuskategorie als Mittel je Ladepunkt-Tag (dashboard/aufbau/specs_views.md, Abschnitt 3).
-- Ladepunkt-Tag: ein Ladepunkt an einem abgeschlossenen Tag, an dem er im Bestand ist (erstmals / entfernt);
-- Tage ab var dashboard_ab. Statuszeit aus agg_tag_ladepunkt der Statusquelle; ohne Statusdaten zählt die ganze Zeit
-- als unbekannt. unbekannt = Fenster − frei − belegt − außer Betrieb (luecke_s steckt schon in den Kategorien).
-- zeitraum: 'Gesamt' (alle abgeschlossenen Tage ab dashboard_ab, monat leer), 'Monat' (alle abgeschlossenen Tage des
--   Monats, laufender Monat bis gestern) oder 'Tag'.
-- tageszeit (Europe/Berlin): '24 h', 'Tag (6–18 Uhr)', 'Nacht (18–6 Uhr)'; Nacht = 0–6 und 18–24 Uhr desselben
--   Kalendertags (ganzer Tag minus 6–18 Uhr; an Tagen mit Zeitumstellung 11 bzw. 13 h).
-- status 'in Betrieb' (KPI, nur 24 h): zeitgewichtete Ø Anzahl Ladepunkte je Tag mit Status frei oder belegt;
--   anteilig = Anteil am Ø Bestand. Die vier Status ergeben zusammen die Länge der Tageszeit und 100 %.
WITH tage AS (
    SELECT CAST(x AS DATE) AS datum,
           epoch(timezone('{{ var("tz") }}', x + INTERVAL 1 DAY) - timezone('{{ var("tz") }}', x)) AS tag_s
    FROM range(TIMESTAMP '{{ var("dashboard_ab") }}',
               CAST(CAST(timezone('{{ var("tz") }}', {{ stand() }}) AS DATE) AS TIMESTAMP),   -- ohne laufenden Tag
               INTERVAL 1 DAY) r(x)
),
bestand AS (
    SELECT t.datum, t.tag_s, d.master_id, {{ ladepunktart('d.max_power_kw') }} AS lpart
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
    SELECT b.datum, b.lpart, '24 h' AS tageszeit, b.tag_s AS fenster,
           coalesce(s.frei_s, 0) AS f, coalesce(s.belegt_s, 0) AS bl, coalesce(s.ausser_betrieb_s, 0) AS ab
    FROM bestand b LEFT JOIN s USING (datum, master_id)
    UNION ALL
    SELECT b.datum, b.lpart, 'Tag (6–18 Uhr)', 43200,
           coalesce(s.frei_6_18_s, 0), coalesce(s.belegt_6_18_s, 0), coalesce(s.ausser_betrieb_6_18_s, 0)
    FROM bestand b LEFT JOIN s USING (datum, master_id)
    UNION ALL
    SELECT b.datum, b.lpart, 'Nacht (18–6 Uhr)', b.tag_s - 43200,
           coalesce(s.frei_s - s.frei_6_18_s, 0), coalesce(s.belegt_s - s.belegt_6_18_s, 0),
           coalesce(s.ausser_betrieb_s - s.ausser_betrieb_6_18_s, 0)
    FROM bestand b LEFT JOIN s USING (datum, master_id)
),
agg AS (
    SELECT
        CASE WHEN grouping(monat) = 1 THEN 'Gesamt' WHEN grouping(datum) = 1 THEN 'Monat' ELSE 'Tag' END AS zeitraum,
        monat, datum, tageszeit,
        CASE WHEN grouping(lpart) = 1 THEN 'Gesamt' ELSE lpart END          AS ladepunktart,
        count(*) AS n, count(DISTINCT datum) AS n_tage,
        avg(f) / 3600 AS frei_h,  avg(bl) / 3600 AS belegt_h,  avg(ab) / 3600 AS ausser_h,
        avg(fenster - f - bl - ab) / 3600 AS unbek_h,
        100 * avg(f / fenster) AS frei_pct, 100 * avg(bl / fenster) AS belegt_pct, 100 * avg(ab / fenster) AS ausser_pct,
        100 * avg((fenster - f - bl - ab) / fenster) AS unbek_pct,
        sum((f + bl) / fenster) AS ib
    FROM (SELECT *, strftime(datum, '%m-%Y') AS monat FROM lt)
    GROUP BY GROUPING SETS ((tageszeit, lpart), (tageszeit),
                            (monat, tageszeit, lpart), (monat, tageszeit),
                            (monat, datum, tageszeit, lpart), (monat, datum, tageszeit))
),
lang AS (
    SELECT a.zeitraum, a.monat, a.datum, a.tageszeit, a.ladepunktart, v.*
    FROM agg a,
    LATERAL (VALUES
        ('in Betrieb',    'absolut',  'Anzahl',  a.ib / a.n_tage),
        ('in Betrieb',    'anteilig', '%',       100 * a.ib / a.n),
        ('frei',          'absolut',  'Stunden', a.frei_h),
        ('frei',          'anteilig', '%',       a.frei_pct),
        ('belegt',        'absolut',  'Stunden', a.belegt_h),
        ('belegt',        'anteilig', '%',       a.belegt_pct),
        ('außer Betrieb', 'absolut',  'Stunden', a.ausser_h),
        ('außer Betrieb', 'anteilig', '%',       a.ausser_pct),
        ('unbekannt',     'absolut',  'Stunden', a.unbek_h),
        ('unbekannt',     'anteilig', '%',       a.unbek_pct)
    ) AS v(status, metrik, einheit, wert)
    WHERE v.status <> 'in Betrieb' OR a.tageszeit = '24 h'   -- in Betrieb hängt kaum von der Tageszeit ab
)
SELECT
    zeitraum, monat, datum, tageszeit, ladepunktart, status, metrik, einheit, wert,
    -- Monat vollständig: Monatsende liegt vor dem laufenden Tag
    CAST(strptime('01-' || monat, '%d-%m-%Y') + INTERVAL 1 MONTH AS DATE)
        <= CAST(timezone('{{ var("tz") }}', {{ stand() }}) AS DATE)                    AS monat_abgeschlossen,
    CAST(strptime('01-' || monat, '%d-%m-%Y') AS DATE)                                  AS monat_beginn,
    {{ ladepunktart_sort('ladepunktart') }}                                             AS ladepunktart_sort,
    CASE tageszeit WHEN '24 h' THEN 0 WHEN 'Tag (6–18 Uhr)' THEN 1 WHEN 'Nacht (18–6 Uhr)' THEN 2 END AS tageszeit_sort,
    CASE status WHEN 'in Betrieb' THEN 0 WHEN 'frei' THEN 1 WHEN 'belegt' THEN 2
                WHEN 'außer Betrieb' THEN 3 WHEN 'unbekannt' THEN 4 END                 AS status_sort,
    (SELECT min(datum) FROM tage) AS erster_tag, (SELECT max(datum) FROM tage) AS letzter_tag,
    timezone('{{ var("tz") }}', {{ stand() }})                                          AS stand   -- Ortszeit
FROM lang
