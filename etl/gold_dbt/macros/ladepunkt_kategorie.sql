{#- Ladepunkt-Kategorie nach Höchstleistung (Vorgabe Nutzer, 30.11.2026) -#}
{% macro ladepunkt_kategorie(kw) -%}
CASE
    WHEN {{ kw }} IS NULL OR {{ kw }} <= 0 THEN 'unbekannt'
    WHEN {{ kw }} <= 22 THEN 'Normalladepunkt (bis 22 kW)'
    WHEN {{ kw }} < 150 THEN 'Schnellladepunkt (über 22 bis 149 kW)'
    WHEN {{ kw }} < 300 THEN 'HPC 150-299 kW'
    WHEN {{ kw }} < 350 THEN 'HPC 300-349 kW'
    ELSE 'HPC ab 350 kW' END
{%- endmacro %}
