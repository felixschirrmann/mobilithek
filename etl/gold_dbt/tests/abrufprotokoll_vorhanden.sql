-- ohne Abrufprotokoll fehlt jeder Abostart und damit alle Statusdaten: dann lieber abbrechen
SELECT 'stg_polls leer' AS fehler WHERE (SELECT count(*) FROM {{ ref('stg_polls') }}) = 0
