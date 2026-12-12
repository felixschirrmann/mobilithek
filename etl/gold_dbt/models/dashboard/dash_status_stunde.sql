-- Dashboard B – Tagesverlauf: Anteil je Statuskategorie an der erfassten Statuszeit je Stunde (Europe/Berlin),
-- aus agg_stunde (nur Statusquellen, abgeschlossene Tage ab var dashboard_ab).
-- Anteil = Sekunden der Kategorie / erfasste Sekunden (frei + belegt + außer Betrieb + unbekannt), über alle Tage
-- der Gruppe zusammengezählt (zeitgewichtet). Ladepunkte ohne Statusdaten zählen nicht mit (anders als dash_status).
-- tage: 'alle Tage', 'Mo–Fr', 'Sa–So' und je Wochentag ('Montag' … 'Sonntag'); Feiertage zählen wie ihr Wochentag.
-- Je Monat (laufender Monat bis gestern, #43).
WITH a AS (
    SELECT strftime(datum, '%Y-%m') AS monat, datum, stunde, {{ ladepunktart_aus_kategorie('ladepunkt_kategorie') }} AS lpart,
           frei_s, belegt_s, ausser_betrieb_s, unbekannt_s, erfasst_s
    FROM {{ ref('agg_stunde') }}
    WHERE tag_abgeschlossen AND datum >= DATE '{{ var("dashboard_ab") }}'
),
-- jeder Tag gehört zu drei Gruppen: alle Tage, Mo–Fr bzw. Sa–So, sein Wochentag
g AS (
    SELECT a.*, v.tage, v.tage_sort
    FROM a,
    LATERAL (VALUES
        ('alle Tage', 0),
        (CASE WHEN isodow(a.datum) <= 5 THEN 'Mo–Fr' ELSE 'Sa–So' END, CASE WHEN isodow(a.datum) <= 5 THEN 1 ELSE 2 END),
        (['Montag', 'Dienstag', 'Mittwoch', 'Donnerstag', 'Freitag', 'Samstag', 'Sonntag'][isodow(a.datum)],
         2 + isodow(a.datum))
    ) AS v(tage, tage_sort)
),
agg AS (
    SELECT monat, tage, tage_sort, stunde,
           CASE WHEN grouping(lpart) = 1 THEN 'Gesamt' ELSE lpart END AS ladepunktart,
           count(DISTINCT datum) AS n_tage,
           sum(frei_s) AS f, sum(belegt_s) AS bl, sum(ausser_betrieb_s) AS ab, sum(unbekannt_s) AS u, sum(erfasst_s) AS e
    FROM g
    GROUP BY GROUPING SETS ((monat, tage, tage_sort, stunde, lpart), (monat, tage, tage_sort, stunde))
)
SELECT agg.monat, m.laufend, agg.tage, agg.tage_sort, agg.stunde, agg.ladepunktart, v.status, '%' AS einheit, 100 * v.s / agg.e AS wert,
       agg.n_tage,
       {{ ladepunktart_sort('agg.ladepunktart') }}                                       AS ladepunktart_sort,
       CASE v.status WHEN 'frei' THEN 1 WHEN 'belegt' THEN 2 WHEN 'außer Betrieb' THEN 3
                     WHEN 'unbekannt' THEN 4 END                                         AS status_sort,
       m.m0 AS erster_tag, m.m1 AS letzter_tag,
       timezone('{{ var("tz") }}', {{ stand() }})                                        AS stand   -- Ortszeit
FROM agg
JOIN ({{ dash_monate() }}) m USING (monat),
LATERAL (VALUES ('frei', agg.f), ('belegt', agg.bl), ('außer Betrieb', agg.ab), ('unbekannt', agg.u)) AS v(status, s)
WHERE agg.e > 0
