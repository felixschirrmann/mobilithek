-- Dashboard: Teile ergeben das Ganze. A: Ladepunktarten = Gesamt je Datenstand, Kennzahl, Metrik; Ladepunkte aller
-- Kreise = KPI Ladepunkte (höchstens 1 % ohne Kreis); je 10.000 Einwohner × Einwohner = absolut.
-- B: die vier Status ergeben 100 % bzw. die Länge der Tageszeit (Tag 12 h; 24 h und Nacht an Tagen mit Zeitumstellung ± 1 h);
-- Tagesverlauf (dash_status_stunde): je Gruppe, Stunde und Ladepunktart 100 %.
-- B je Monat, Bundesland, Kreis (dash_status_gruppe): mit bestand gewichtet = Gesamtwert aus dash_status
-- ('in Betrieb' absolut: Summe = Gesamtwert); je Eintrag ergeben die vier Status 100 % bzw. die Länge der Tageszeit.
-- A: KPI Ladeleistung stationsbasiert in allen vier Filterwerten gleich.
-- C (je Monat): Anzahl je Ladepunktart = Summe der Verteilung der Dauer; Verteilung der Ladepunkt-Tage anteilig 100 %;
-- Deutschland in dash_ladevorgang_region = Gesamtwert aus dash_ladevorgang.
-- D: Zähler höchstens Nenner, Anteile zwischen 0 und 100 %.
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
    SELECT monat, tageszeit, ladepunktart, metrik, sum(wert) AS teile,
           CASE WHEN metrik = 'anteilig' THEN 100 WHEN tageszeit = '24 h' THEN 24 ELSE 12 END AS ganzes,
           CASE WHEN metrik = 'absolut' AND tageszeit <> 'Tag (6–18 Uhr)' THEN 1.0001 ELSE 1e-6 END AS toleranz
    FROM {{ ref('dash_status') }}
    WHERE status <> 'in Betrieb'
    GROUP BY monat, tageszeit, ladepunktart, metrik
),
sb AS (   -- KPI Ladeleistung stationsbasiert: in jeder Ladepunktart derselbe Wert (Filter wirkt nicht)
    SELECT datenstand || ' stationsbasiert' AS was, max(wert) - min(wert) AS diff, count(*) AS n
    FROM {{ ref('dash_ladepunkt') }}
    WHERE anzeige = 'KPI' AND kennzahl = 'Ladeleistung stationsbasiert'
    GROUP BY datenstand
),
st AS (
    SELECT monat || ' ' || tage || ' ' || stunde || ' ' || ladepunktart AS was, sum(wert) AS teile
    FROM {{ ref('dash_status_stunde') }}
    GROUP BY monat, tage, stunde, ladepunktart
),
gg AS (   -- dash_status_gruppe zusammengefasst
    SELECT monat, gruppe, tageszeit, ladepunktart, status, metrik,
           CASE WHEN status = 'in Betrieb' AND metrik = 'absolut' THEN sum(wert)
                ELSE sum(wert * bestand) / sum(bestand) END AS wert
    FROM {{ ref('dash_status_gruppe') }}
    GROUP BY monat, gruppe, tageszeit, ladepunktart, status, metrik
),
gs AS (   -- Soll: jede Gruppe muss jede Gesamtzeile treffen
    SELECT d.monat, x.gruppe, d.tageszeit, d.ladepunktart, d.status, d.metrik, d.wert
    FROM {{ ref('dash_status') }} d
    CROSS JOIN (VALUES ('Bundesland'), ('Kreis')) x(gruppe)
),
ge AS (
    SELECT monat, gruppe, coalesce(id, '') AS id, name, coalesce(bundesland, '') AS bundesland, tageszeit, ladepunktart, metrik, sum(wert) AS teile,
           CASE WHEN metrik = 'anteilig' THEN 100 WHEN tageszeit = '24 h' THEN 24 ELSE 12 END AS ganzes,
           CASE WHEN metrik = 'absolut' AND tageszeit <> 'Tag (6–18 Uhr)' THEN 1.0001 ELSE 1e-6 END AS toleranz
    FROM {{ ref('dash_status_gruppe') }}
    WHERE status <> 'in Betrieb'
    GROUP BY monat, gruppe, coalesce(id, ''), name, coalesce(bundesland, ''), tageszeit, ladepunktart, metrik
),
lv AS (   -- Anzahl (aus agg_tag_ladepunkt) = Ladevorgänge der Dauer-Verteilung (aus fct_ladevorgang)
    SELECT w.monat || ' ' || w.ladepunktart AS was, w.wert AS ganzes,
           (SELECT sum(x.wert) FROM {{ ref('dash_ladevorgang') }} x
            WHERE x.anzeige = 'Verteilung' AND x.kennzahl = 'Ladevorgangsdauer' AND x.masz = 'absolut'
              AND x.monat = w.monat AND x.ladepunktart = w.ladepunktart) AS teile
    FROM {{ ref('dash_ladevorgang') }} w
    WHERE w.anzeige = 'Wert' AND w.kennzahl = 'Ladevorgänge' AND w.masz = 'Anzahl'
),
lva AS (
    SELECT monat || ' ' || kennzahl || ' ' || ladepunktart AS was, sum(wert) AS teile
    FROM {{ ref('dash_ladevorgang') }}
    WHERE anzeige = 'Verteilung' AND masz = 'anteilig'
    GROUP BY monat, kennzahl, ladepunktart
),
lvd AS (
    SELECT w.monat || ' ' || w.ladepunktart AS was, w.wert AS ganzes, r.n_ladevorgaenge AS teile
    FROM {{ ref('dash_ladevorgang') }} w
    LEFT JOIN {{ ref('dash_ladevorgang_region') }} r
           ON r.ebene = 'Deutschland' AND r.monat = w.monat AND r.ladepunktart = w.ladepunktart
    WHERE w.anzeige = 'Wert' AND w.kennzahl = 'Ladevorgänge' AND w.masz = 'Anzahl'
),
dq AS (SELECT monat || ' ' || kachel AS was, zaehler, nenner, anteil_pct FROM {{ ref('dash_datenqualitaet') }})
SELECT 'A' AS tabelle, was, teile - ganzes AS diff
FROM a WHERE abs(teile - ganzes) > 1e-9 * greatest(1, abs(ganzes))   -- Rundung bei großen Summen
UNION ALL
SELECT 'A Kreise', was, teile - ganzes FROM kr WHERE teile > ganzes OR teile < 0.99 * ganzes
UNION ALL
SELECT 'A Einwohner', was, teile - ganzes FROM ew WHERE abs(teile - ganzes) > 1e-6 * greatest(1, abs(ganzes))
UNION ALL
SELECT 'B', monat || ' ' || tageszeit || ' ' || ladepunktart || ' ' || metrik, teile - ganzes
FROM b WHERE abs(teile - ganzes) > toleranz
UNION ALL
SELECT 'B Stunde', was, teile - 100 FROM st WHERE abs(teile - 100) > 1e-6
UNION ALL
SELECT 'A stationsbasiert', was, diff FROM sb WHERE diff > 1e-6 OR n <> 4
UNION ALL
SELECT 'B Gruppe gesamt', concat_ws(' ', monat, gruppe, tageszeit, ladepunktart, status, metrik), g.wert - s.wert
FROM gs s FULL JOIN gg g USING (monat, gruppe, tageszeit, ladepunktart, status, metrik)
WHERE g.wert IS NULL OR s.wert IS NULL OR abs(g.wert - s.wert) > 1e-6 * greatest(1, abs(s.wert))
UNION ALL
SELECT 'B Gruppe Teile', concat_ws(' ', monat, gruppe, id, name, bundesland, tageszeit, ladepunktart, metrik), teile - ganzes
FROM ge WHERE abs(teile - ganzes) > toleranz
UNION ALL
SELECT 'C Anzahl/Dauer', was, coalesce(teile, 0) - ganzes FROM lv WHERE abs(coalesce(teile, 0) - ganzes) > 0.001 * ganzes
UNION ALL
SELECT 'C Verteilung', was, teile - 100 FROM lva WHERE abs(teile - 100) > 1e-6
UNION ALL
SELECT 'C Deutschland', was, coalesce(teile, 0) - ganzes FROM lvd WHERE teile IS NULL OR teile <> ganzes
UNION ALL
SELECT 'D Anteil', was, zaehler - nenner FROM dq
WHERE zaehler > nenner OR zaehler < 0 OR anteil_pct NOT BETWEEN 0 AND 100
