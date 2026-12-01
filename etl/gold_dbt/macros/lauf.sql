{#- Laufbereich: build_gold_dbt.py übergibt den Stand und die Tage, die neu gerechnet werden.
    iv_von/iv_bis: Tage für fct_status_intervall
    av_von/av_bis: Tage für fct_ladevorgang, agg_tag_ladepunkt (und deren Monate für agg_monat_ladepunkt);
                   beim Neuaufbau in Blöcken 2 Tage hinter iv, weil ein Ladevorgang bis zu 2 Folgetage liest -#}

{% macro stand() -%}
TIMESTAMPTZ '{{ var("stand") }}'
{%- endmacro %}

{#- Beginn eines Kalendertags (Europe/Berlin) als Zeitpunkt; d = Datum als Text oder date -#}
{% macro tag_beginn(d) -%}
timezone('{{ var("tz") }}', TIMESTAMP '{{ d }} 00:00:00')
{%- endmacro %}

{#- Liste der Tage (date) von var(art_von) bis var(art_bis); leer, solange die Variablen fehlen (Parsen) -#}
{% macro lauf_tage(art) -%}
  {%- set von, bis = var(art ~ '_von'), var(art ~ '_bis') -%}
  {%- set tage = [] -%}
  {%- if von and bis -%}
    {%- set a = modules.datetime.date.fromisoformat(von | string) -%}
    {%- set b = modules.datetime.date.fromisoformat(bis | string) -%}
    {%- for i in range((b - a).days + 1) -%}
      {%- do tage.append(a + modules.datetime.timedelta(days=i)) -%}
    {%- endfor -%}
  {%- elif execute -%}
    {{ exceptions.raise_compiler_error("Variablen " ~ art ~ "_von/" ~ art ~ "_bis fehlen (Start über build_gold_dbt.py)") }}
  {%- endif -%}
  {{ return(tage) }}
{%- endmacro %}

{#- Vor dem Anhängen: Zeilen der neu gerechneten Tage löschen (pre_hook der tagesweisen Modelle) -#}
{% macro tage_loeschen(art) -%}
  {%- if is_incremental() -%}
DELETE FROM {{ this }} WHERE datum BETWEEN DATE '{{ var(art ~ "_von") }}' AND DATE '{{ var(art ~ "_bis") }}'
  {%- endif -%}
{%- endmacro %}

{#- dasselbe für Monate (agg_monat_ladepunkt) -#}
{% macro monate_loeschen() -%}
  {%- if is_incremental() -%}
DELETE FROM {{ this }} WHERE monat BETWEEN '{{ var("av_von")[:7] }}' AND '{{ var("av_bis")[:7] }}'
  {%- endif -%}
{%- endmacro %}

{#- Silver-Statusdateien, die Meldungen für Tag d enthalten können (Index von build_gold_dbt.py):
    Partition datum = UTC-Tag von last_updated, oder Abrufzeit zwischen Vortag und Tagesende -#}
{% macro status_dateien(d) -%}
  {%- if not execute -%}{{ return([]) }}{%- endif -%}
  {%- set q -%}
    WITH g AS (SELECT epoch({{ tag_beginn(d) }}) AS a, epoch({{ tag_beginn(d + modules.datetime.timedelta(days=1)) }}) AS b)
    SELECT '{{ pfad("silver") }}/' || f.pfad FROM read_parquet('{{ pfad("dateien") }}') f, g
    WHERE f.datum IN (CAST(CAST(to_timestamp(g.a) AS DATE) AS VARCHAR),
                      CAST(CAST(to_timestamp(g.b) - INTERVAL 1 MICROSECOND AS DATE) AS VARCHAR))
       OR (f.fmax >= g.a - 86400 AND f.fmin < g.b)
    ORDER BY 1
  {%- endset -%}
  {{ return(run_query(q).columns[0].values()) }}
{%- endmacro %}
