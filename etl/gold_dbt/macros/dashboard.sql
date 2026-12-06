{#- Ladepunktart fürs Dashboard: NLP bis 22 kW, SLP über 22 bis 149 kW, HPC ab 150 kW, unbekannt ohne Leistungsangabe
    (die drei HPC-Klassen aus ladepunkt_kategorie zusammengefasst) -#}
{% macro ladepunktart(kw) -%}
CASE WHEN {{ kw }} IS NULL OR {{ kw }} <= 0 THEN 'unbekannt'
     WHEN {{ kw }} <= 22 THEN 'NLP'
     WHEN {{ kw }} < 150 THEN 'SLP'
     ELSE 'HPC' END
{%- endmacro %}

{#- Reihenfolge der Ladepunktart im Dashboard -#}
{% macro ladepunktart_sort(spalte) -%}
CASE {{ spalte }} WHEN 'Gesamt' THEN 0 WHEN 'NLP' THEN 1 WHEN 'SLP' THEN 2 WHEN 'HPC' THEN 3 WHEN 'unbekannt' THEN 4 END
{%- endmacro %}

{#- Ladepunktart aus ladepunkt_kategorie (gleiche Grenzen wie ladepunktart; HPC-Klassen zusammengefasst) -#}
{% macro ladepunktart_aus_kategorie(kat) -%}
CASE WHEN {{ kat }} LIKE 'Normal%' THEN 'NLP'
     WHEN {{ kat }} LIKE 'Schnell%' THEN 'SLP'
     WHEN {{ kat }} LIKE 'HPC%' THEN 'HPC'
     ELSE 'unbekannt' END
{%- endmacro %}
