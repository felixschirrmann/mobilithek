-- Dashboard B – Verfügbarkeit je Betreiber (Rangliste): alle Betreiber, Zeitraum Gesamt, je Tageszeit und Ladepunktart
-- (Gesamt = alle Arten). Die Mindestgröße (Ø Ladepunkte) und die Auswahl der Zeilen wendet die Seite an.
-- bestand = Ø Anzahl Ladepunkte je Tag in dieser Ladepunktart; *_pct = zeitgewichteter Anteil an der Tageszeit
-- (Basis wie dash_status_gruppe). rang_anzahl / rang_leistung: Top 10 je Ladepunktart wie in Dashboard A (dash_ladepunkt_rang,
-- Datenstand aktuell), sonst NULL. Ladepunkte ohne Betreiber stehen unter 'ohne Angabe' (Seite blendet aus).
WITH lt AS (SELECT * FROM {{ ref('int_dash_status_lt') }}),
tage AS (SELECT count(DISTINCT datum) AS n_tage, min(datum) AS erster_tag, max(datum) AS letzter_tag FROM lt),
agg AS (
    SELECT lt.betreiber, lt.tageszeit,
           CASE WHEN grouping(lt.lpart) = 1 THEN 'Gesamt' ELSE lt.lpart END AS ladepunktart,
           count(*) / any_value(t.n_tage)                                       AS bestand,
           100 * sum(lt.f / lt.fenster) / count(*)                              AS frei_pct,
           100 * sum(lt.bl / lt.fenster) / count(*)                             AS belegt_pct,
           100 * sum(lt.ab / lt.fenster) / count(*)                             AS ausser_pct,
           100 * sum((lt.fenster - lt.f - lt.bl - lt.ab) / lt.fenster) / count(*) AS unbekannt_pct,
           any_value(t.erster_tag) AS erster_tag, any_value(t.letzter_tag) AS letzter_tag
    FROM lt CROSS JOIN tage t
    GROUP BY GROUPING SETS ((lt.betreiber, lt.tageszeit, lt.lpart), (lt.betreiber, lt.tageszeit))
),
rang AS (
    SELECT name AS betreiber, ladepunktart,
           min(rang) FILTER (WHERE kennzahl = 'Anzahl')       AS rang_anzahl,
           min(rang) FILTER (WHERE kennzahl = 'Ladeleistung') AS rang_leistung
    FROM {{ ref('dash_ladepunkt_rang') }}
    WHERE datenstand = 'aktuell' AND gruppe = 'Betreiber' AND metrik = 'absolut' AND rang <= 10
    GROUP BY name, ladepunktart
)
SELECT agg.*, rang.rang_anzahl, rang.rang_leistung,
       {{ ladepunktart_sort('ladepunktart') }} AS ladepunktart_sort,
       CASE tageszeit WHEN '24 h' THEN 0 WHEN 'Tag (6–18 Uhr)' THEN 1 WHEN 'Nacht (18–6 Uhr)' THEN 2 END AS tageszeit_sort,
       timezone('{{ var("tz") }}', {{ stand() }}) AS stand   -- Ortszeit
FROM agg LEFT JOIN rang USING (betreiber, ladepunktart)
