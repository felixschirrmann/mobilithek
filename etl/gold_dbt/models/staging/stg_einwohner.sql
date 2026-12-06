-- Einwohner je Kreis (NUTS 3) am Stichtag, Eurostat demo_r_pjanaggr3; Erzeugung: etl/ref/make_einwohner_ref.py
SELECT nuts_id, einwohner, stichtag
FROM read_csv('{{ pfad("ref") }}/einwohner_nuts3_de.csv', header = true,
              columns = {'nuts_id': 'VARCHAR', 'einwohner': 'BIGINT', 'stichtag': 'DATE'})
