-- Dashboard: Teile ergeben das Ganze. A: Ladepunktarten = Gesamt je Datenstand, Ebene, Kennzahl, Metrik.
-- B: die vier Status ergeben 100 % bzw. die Länge der Tageszeit (Tag 12 h; 24 h und Nacht an Tagen mit Zeitumstellung ± 1 h).
{{ config(tags=['nach_tagesweise']) }}
WITH a AS (
    SELECT datenstand, ebene, kennzahl, metrik,
           sum(wert) FILTER (WHERE ladepunktart <> 'Gesamt') AS teile,
           max(wert) FILTER (WHERE ladepunktart = 'Gesamt') AS ganzes
    FROM {{ ref('dash_ladepunkt') }}
    WHERE anzeige = 'nach Ladepunktart'
    GROUP BY datenstand, ebene, kennzahl, metrik
),
b AS (
    SELECT zeitraum, monat, datum, tageszeit, ladepunktart, metrik, sum(wert) AS teile,
           CASE WHEN metrik = 'anteilig' THEN 100 WHEN tageszeit = '24 h' THEN 24 ELSE 12 END AS ganzes,
           CASE WHEN metrik = 'absolut' AND tageszeit <> 'Tag (6–18 Uhr)' THEN 1.0001 ELSE 1e-6 END AS toleranz
    FROM {{ ref('dash_status') }}
    WHERE status <> 'in Betrieb'
    GROUP BY zeitraum, monat, datum, tageszeit, ladepunktart, metrik
)
SELECT 'A' AS tabelle, datenstand || ' ' || ebene || ' ' || kennzahl || ' ' || metrik AS was, teile - ganzes AS diff
FROM a WHERE abs(teile - ganzes) > 1e-9 * greatest(1, abs(ganzes))   -- Rundung bei großen Summen
UNION ALL
SELECT 'B', zeitraum || ' ' || monat || ' ' || coalesce(CAST(datum AS VARCHAR), '') || ' ' || tageszeit || ' '
            || ladepunktart || ' ' || metrik, teile - ganzes
FROM b WHERE abs(teile - ganzes) > toleranz
