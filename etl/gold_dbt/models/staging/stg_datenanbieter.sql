-- Anzeigenamen der Datenanbieter (Angebote der Mobilithek, Name ohne _dyn/_stat) für das Dashboard; Pflege von Hand
SELECT * FROM read_csv('{{ pfad("ref") }}/datenanbieter.csv', header = true, all_varchar = true)
