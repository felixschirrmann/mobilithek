-- fct_preis: Abschnitte je Ladepunkt schließen lückenlos aneinander an, und benachbarte Abschnitte haben
-- verschiedene Preise (sonst wäre es keine echte Änderung). Ergebnis = fehlerhafte Zeilen.
WITH f AS (SELECT *, lead(gueltig_von) OVER w AS naechster_von, lead(nr) OVER w AS naechste_nr,
                  lag({'k': kwh_preis, 'm': minuten_preis, 'b': blockier_preis, 'ba': blockier_ab_min, 'bb': blockier_bezug, 'g': grundpreis,
                       't': tageszeitabhaengig}) OVER w AS vorher,
                  {'k': kwh_preis, 'm': minuten_preis, 'b': blockier_preis, 'ba': blockier_ab_min, 'bb': blockier_bezug, 'g': grundpreis,
                   't': tageszeitabhaengig} AS preis
           FROM {{ ref('fct_preis') }} WINDOW w AS (PARTITION BY master_id ORDER BY nr))
SELECT * FROM f
WHERE gueltig_bis IS DISTINCT FROM naechster_von
   OR (naechste_nr IS NOT NULL AND naechste_nr <> nr + 1)
   OR gueltig_bis <= gueltig_von
   OR (nr > 1 AND preis IS NOT DISTINCT FROM vorher)
