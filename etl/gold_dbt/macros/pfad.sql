{#- Pfade (mit /) kommen als Umgebungsvariablen von build_gold_dbt.py: silver, abrufe, gold, ref, config -#}
{% macro pfad(art) -%}
{{ env_var('MOBILITHEK_' ~ art | upper) }}
{%- endmacro %}
