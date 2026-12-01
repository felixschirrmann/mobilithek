{#- Zugangshinweis aus dem Standortnamen (Vorgabe Nutzer, 1.12.2026; Entwurf validation/zugang_hinweis.sql).
    Leer = kein Hinweis (meist öffentlich). Nur ein Hinweis, keine Zusicherung: viele Betreiber nennen den Zugang nicht. -#}
{% macro zugang_hinweis(name) -%}
CASE
    WHEN regexp_matches(lower({{ name }}),
             'privat|nicht[ -]?öffentlich|kein öffentliches|\bintern\b|\binterne[rs]?\b|mitarbeiter|employee')
        THEN 'privat / Mitarbeiter'
    WHEN regexp_matches(lower({{ name }}),
             'kundenparkplatz|nur für|only for|hotelgäste|anwohner|fuhrpark|firmenladen|firmenzentrale')
         AND NOT regexp_matches(lower({{ name }}), '(^|[^t] )öffentlich')
        THEN 'eingeschränkt (Kunden, Firma, Fuhrpark)' END
{%- endmacro %}
