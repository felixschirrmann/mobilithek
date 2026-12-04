-- Gesamtstand-Pakete aus Silver (parse_dyn.py); leer, solange es noch keine Datei gibt
{%- set n = 0 %}
{%- if execute %}
{%- set n = run_query("SELECT count(*) FROM glob('" ~ pfad("silver") ~ "/gesamtstaende/*.parquet')").columns[0].values()[0] %}
{%- endif %}
{%- if n > 0 %}
SELECT * FROM read_parquet('{{ pfad("silver") }}/gesamtstaende/*.parquet', union_by_name = true)
{%- else %}
SELECT NULL::VARCHAR sub, NULL::VARCHAR betreiber, NULL::TIMESTAMPTZ fetched_utc, NULL::VARCHAR source_file,
       NULL::TIMESTAMPTZ publication_time, NULL::BOOLEAN container, NULL::VARCHAR protokoll, NULL::INTEGER n_lp,
       NULL::INTEGER n_bekannt, NULL::BOOLEAN vollstaendig, NULL::INTEGER n_korrektur, NULL::INTEGER n_nicht_gemeldet
WHERE false
{%- endif %}
