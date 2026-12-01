-- Preisstände je Angebotszeile und Herkunft (dyn/stat): ab wann ein Preisstand gilt
SELECT DISTINCT quelle, betreiber, point_id, gueltig_ab FROM {{ ref('int_preis_zeile') }}
