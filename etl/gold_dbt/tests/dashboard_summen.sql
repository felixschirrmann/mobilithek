-- Dashboard: Teile ergeben das Ganze. A: Ladepunktarten = Gesamt je Datenstand, Kennzahl, Metrik; Ladepunkte aller
-- Kreise = KPI Ladepunkte (höchstens 1 % ohne Kreis); je 10.000 Einwohner × Einwohner = absolut.
-- B: die vier Status ergeben 100 % bzw. die Länge der Tageszeit (Tag 12 h; 24 h und Nacht an Tagen mit Zeitumstellung ± 1 h);
-- Tagesverlauf (dash_status_stunde): je Gruppe, Stunde und Ladepunktart 100 %.
-- A: KPI Ladeleistung stationsbasiert in allen vier Filterwerten gleich.
{{ config(tags=['nach_tagesweise']) }}
WITH a AS (
    SELECT datenstand || ' ' || kennzahl || ' ' || metrik AS was,
           sum(wert) FILTER (WHERE ladepunktart <> 'Gesamt') AS teile,
           max(wert) FILTER (WHERE ladepunktart = 'Gesamt') AS ganzes
    FROM {{ ref('dash_ladepunkt') }}
    WHERE anzeige = 'nach Ladepunktart'
    GROUP BY datenstand, kennzahl, metrik
),
kr AS (
    SELECT k.datenstand || ' ' || k.ladepunktart AS was, sum(c.wert) AS teile, max(k.wert) AS ganzes
    FROM {{ ref('dash_ladepunkt') }} k
    JOIN {{ ref('dash_ladepunkt_kreis') }} c USING (datenstand, ladepunktart)
    WHERE k.anzeige = 'KPI' AND k.kennzahl = 'Ladepunkte' AND k.metrik = 'absolut' AND c.kennzahl = 'Anzahl'
      AND c.metrik = 'absolut'
    GROUP BY ALL
),
ew AS (
    SELECT a.datenstand || ' ' || a.ladepunktart || ' ' || a.kennzahl || ' ' || a.kreis_id AS was,
           e.wert * a.einwohner / 10000 AS teile, a.wert AS ganzes
    FROM {{ ref('dash_ladepunkt_kreis') }} a
    JOIN {{ ref('dash_ladepunkt_kreis') }} e USING (datenstand, ladepunktart, kennzahl, kreis_id)
    WHERE a.metrik = 'absolut' AND e.metrik = 'je 10.000 Einwohner'
),
b AS (
    SELECT zeitraum, monat, datum, tageszeit, ladepunktart, metrik, sum(wert) AS teile,
           CASE WHEN metrik = 'anteilig' THEN 100 WHEN tageszeit = '24 h' THEN 24 ELSE 12 END AS ganzes,
           CASE WHEN metrik = 'absolut' AND tageszeit <> 'Tag (6–18 Uhr)' THEN 1.0001 ELSE 1e-6 END AS toleranz
    FROM {{ ref('dash_status') }}
    WHERE status <> 'in Betrieb'
    GROUP BY zeitraum, monat, datum, tageszeit, ladepunktart, metrik
),
sb AS (   -- KPI Ladeleistung stationsbasiert: in jeder Ladepunktart derselbe Wert (Filter wirkt nicht)
    SELECT datenstand || ' stationsbasiert' AS was, max(wert) - min(wert) AS diff, count(*) AS n
    FROM {{ ref('dash_ladepunkt') }}
    WHERE anzeige = 'KPI' AND kennzahl = 'Ladeleistung stationsbasiert'
    GROUP BY datenstand
),
st AS (
    SELECT tage || ' ' || stunde || ' ' || ladepunktart AS was, sum(wert) AS teile
    FROM {{ ref('dash_status_stunde') }}
    GROUP BY tage, stunde, ladepunktart
)
SELECT 'A' AS tabelle, was, teile - ganzes AS diff
FROM a WHERE abs(teile - ganzes) > 1e-9 * greatest(1, abs(ganzes))   -- Rundung bei großen Summen
UNION ALL
SELECT 'A Kreise', was, teile - ganzes FROM kr WHERE teile > ganzes OR teile < 0.99 * ganzes
UNION ALL
SELECT 'A Einwohner', was, teile - ganzes FROM ew WHERE abs(teile - ganzes) > 1e-6 * greatest(1, abs(ganzes))
UNION ALL
SELECT 'B', zeitraum || ' ' || coalesce(monat, '') || ' ' || coalesce(CAST(datum AS VARCHAR), '') || ' ' || tageszeit || ' '
            || ladepunktart || ' ' || metrik, teile - ganzes
FROM b WHERE abs(teile - ganzes) > toleranz
UNION ALL
SELECT 'B Stunde', was, teile - 100 FROM st WHERE abs(teile - 100) > 1e-6
UNION ALL
SELECT 'A stationsbasiert', was, diff FROM sb WHERE diff > 1e-6 OR n <> 4
