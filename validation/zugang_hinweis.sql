-- Entwurf: Zugangshinweis aus site_name (privat / eingeschränkt). Vorlage für die Spalte zugang_hinweis in dim_ladepunkt.
-- Erwartet die View dim_ladepunkt (z. B. im Notebook).
WITH k AS (
    SELECT *,
        CASE
            WHEN regexp_matches(lower(site_name), 'privat|nicht[ -]?öffentlich|kein öffentliches|\bintern\b|\binterne[rs]?\b|mitarbeiter|employee')
                THEN 'privat / Mitarbeiter'
            WHEN regexp_matches(lower(site_name), 'kundenparkplatz|nur für|only for|hotelgäste|anwohner|fuhrpark|firmenladen|firmenzentrale')
                 AND NOT regexp_matches(lower(site_name), '(^|[^t] )öffentlich')
                THEN 'eingeschränkt (Kunden, Firma, Fuhrpark)'
        END AS zugang_hinweis
    FROM dim_ladepunkt
    WHERE aktiv
)
SELECT zugang_hinweis, count(*) AS ladepunkte, count(DISTINCT site_name) AS standortnamen,
       count(DISTINCT betreiber_name) AS betreiber
FROM k
GROUP BY ALL ORDER BY ladepunkte DESC
