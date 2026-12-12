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

{#- Monatstabellen des Dashboards (inkrementell, je Monat einmal gerechnet): vor dem Anhängen alle Monate ab dem
    ersten noch laufenden Monat bzw. ab dem Monat von var('neu_von') löschen (ab dort haben sich die Tageswerte
    geändert). Das Modell rechnet danach alle Monate nach dem letzten verbliebenen neu (dash_monate_neu). -#}
{% macro dash_monate_loeschen() -%}
  {%- if is_incremental() -%}
DELETE FROM {{ this }} WHERE monat >= least(coalesce((SELECT min(monat) FROM {{ this }} WHERE laufend), '9999-12'),
                                            '{{ (var("neu_von") or "9999-12")[:7] }}')
  {%- endif -%}
{%- endmacro %}

{#- Bedingung für die Spalte monat ('JJJJ-MM'): nur Monate, die noch nicht in der Tabelle stehen -#}
{% macro dash_monate_neu(spalte='monat') -%}
  {%- if is_incremental() -%}
{{ spalte }} > coalesce((SELECT max(monat) FROM {{ this }}), '')
  {%- else -%}
true
  {%- endif -%}
{%- endmacro %}

{#- Monate des Dashboards B und C: abgeschlossene Tage ab var('dashboard_ab') bis gestern (Europe/Berlin), nur Monate
    ab dem 1. (der angebrochene erste Monat November 2026 mit nur dem 30.11. fehlt, Nutzer 12.12.2026, #43);
    m0/m1 = erster/letzter Tag, laufend = Monat noch nicht zu Ende, n_tage = Zahl der Tage -#}
{% macro dash_monate() -%}
SELECT strftime(x, '%Y-%m') AS monat, CAST(min(x) AS DATE) AS m0, CAST(max(x) AS DATE) AS m1,
       CAST(max(x) AS DATE) < last_day(CAST(max(x) AS DATE)) AS laufend, count(*) AS n_tage
FROM range(TIMESTAMP '{{ var("dashboard_ab") }}',
           CAST(CAST(timezone('{{ var("tz") }}', {{ stand() }}) AS DATE) AS TIMESTAMP), INTERVAL 1 DAY) r(x)
GROUP BY 1
HAVING day(min(x)) = 1
{%- endmacro %}
