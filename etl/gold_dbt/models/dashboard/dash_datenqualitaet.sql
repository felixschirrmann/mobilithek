-- Dashboard D – Datenqualität: eine Zeile je Monat und Kachel mit Zähler, Nenner und Anteil über alle Betreiber
-- (keine Namen, keine Schwellen; dashboard/aufbau/specs_dashboard.md Abschnitt 4). Jede Kachel = Anteil der
-- Ladepunkte, für die die Angabe gemeldet wird.
-- Monate ab var('dashboard_ab') bis zum Monat des Stands; Stichtag = Monatsende, im laufenden Monat der Stand.
-- Ladepunkte je Monat = Bestand am Stichtag (erstmals <= Stichtag, nicht vorher entfernt). Ladeleistung, IDs und
-- Stecker ohne Historie (heutiger Stand, wie Dashboard A). Statusmeldung: Statuszeit an abgeschlossenen Tagen des
-- Monats, nur die Statusquelle. Ladepreis und Mehrwertsteuer direkt aus Silver `preise` (Preise werden in Gold nicht
-- ausgewertet): gemeldet, sobald eine Quelle des Ladepunkts bis zum Stichtag eine Preiszeile mit Wert bzw. mit
-- Steuersatz hatte. Minutenpreis und Blockiergebühr wie bis 12.12.2026 in fct_preis (SCHEMA.md 4.7): Minutenpreis =
-- Preis je Minute ab Ladebeginn; Blockiergebühr = Preis je Minute über 0, der erst ab Minute X gilt oder sich auf das
-- Ladeende bzw. Minuten ohne Laden bezieht (Minute und Bezug auch aus dem Hinweistext, weil das AFIR-Profil dafür kein
-- eigenes Feld hat).
{%- set tz = var('tz') %}
WITH
stand AS (SELECT {{ stand() }} AS t, CAST(timezone('{{ tz }}', {{ stand() }}) AS DATE) AS heute),
monate AS (
    SELECT strftime(m, '%Y-%m') AS monat,
           least(timezone('{{ tz }}', m + INTERVAL 1 MONTH), s.t) AS stichtag,
           CAST(m + INTERVAL 1 MONTH AS DATE) > s.heute AS laufend
    FROM stand s,
         range(date_trunc('month', TIMESTAMP '{{ var("dashboard_ab") }}'),
               CAST(s.heute AS TIMESTAMP) + INTERVAL 1 DAY, INTERVAL 1 MONTH) r(m)
),
-- Minutenpreise: ab welcher Minute (from_minute, sonst aus dem Hinweistext) und wovon aus gezählt
pz AS (SELECT betreiber, point_id, gueltig_ab, price_type, value, tax_rate,
              price_type = 'pricePerMinute' AND
              coalesce(from_minute, try_cast(regexp_extract(lower(price_note), '(nach|ab) (\d+) ?min', 2) AS INTEGER), 0) = 0
              AND NOT coalesce(regexp_matches(lower(price_note), 'ladeende|ende des ladevorgang|nicht l(ä|ae)dt|ohne (zu )?laden'), false)
                  AS ab_ladebeginn
       FROM {{ ref('stg_silver_preise') }} WHERE value IS NOT NULL),
-- erster Zeitpunkt, ab dem eine Quelle des Ladepunkts die Angabe meldet
preis AS (SELECT z.master_id, min(p.gueltig_ab) AS preis_ab,
                 min(p.gueltig_ab) FILTER (WHERE p.price_type = 'pricePerMinute' AND p.ab_ladebeginn) AS minuten_ab,
                 min(p.gueltig_ab) FILTER (WHERE p.price_type = 'pricePerMinute' AND p.value > 0 AND NOT p.ab_ladebeginn)
                     AS blockier_ab,
                 min(p.gueltig_ab) FILTER (WHERE p.tax_rate IS NOT NULL) AS steuer_ab
          FROM pz p
          JOIN {{ ref('map_ladepunkt_zuordnung') }} z ON z.quelle = p.betreiber AND z.point_id = p.point_id
          GROUP BY z.master_id),
-- Statuszeit je Ladepunkt und Monat (abgeschlossene Tage)
statuszeit AS (SELECT strftime(datum, '%Y-%m') AS monat, master_id, sum(erfasst_s) AS erfasst_s,
                      min(datum) AS erster_tag, max(datum) AS letzter_tag
               FROM {{ ref('agg_tag_ladepunkt') }}
               WHERE ist_statusquelle AND tag_abgeschlossen AND datum >= DATE '{{ var("dashboard_ab") }}'
               GROUP BY ALL),
lp AS (
    SELECT m.monat, d.master_id,
           coalesce(d.max_power_kw > 0, false) AS leistung,
           coalesce(st.erfasst_s > 0, false) AS status,
           coalesce(d.evse_id <> '', false) AS evse_id,
           coalesce(d.bnetza_id <> '', false) AS bnetza_id,
           coalesce(d.connectors <> '', false) AS stecker,
           coalesce(p.preis_ab <= m.stichtag, false) AS preis,
           coalesce(p.minuten_ab <= m.stichtag, false) AS minuten,
           coalesce(p.blockier_ab <= m.stichtag, false) AS blockier,
           coalesce(p.steuer_ab <= m.stichtag, false) AS mwst
    FROM monate m
    JOIN {{ ref('dim_ladepunkt') }} d ON d.erstmals <= m.stichtag AND (d.entfernt IS NULL OR d.entfernt > m.stichtag)
    LEFT JOIN statuszeit st ON st.monat = m.monat AND st.master_id = d.master_id
    LEFT JOIN preis p ON p.master_id = d.master_id
),
werte AS (
    SELECT monat, x.*
    FROM (SELECT monat, count(*) AS n,
                 count(*) FILTER (WHERE leistung) AS leistung, count(*) FILTER (WHERE status) AS status,
                 count(*) FILTER (WHERE evse_id) AS evse_id, count(*) FILTER (WHERE bnetza_id) AS bnetza_id,
                 count(*) FILTER (WHERE stecker) AS stecker, count(*) FILTER (WHERE preis) AS preis,
                 count(*) FILTER (WHERE minuten) AS minuten, count(*) FILTER (WHERE blockier) AS blockier,
                 count(*) FILTER (WHERE mwst) AS mwst
          FROM lp GROUP BY monat),
    LATERAL (VALUES
        (1, 'Ladepunkt-Ladeleistung in kW', leistung, n),
        (2, 'Statusmeldung', status, n),
        (3, 'EVSE-ID', evse_id, n),
        (4, 'BNetzA-ID', bnetza_id, n),
        (5, 'Steckertyp', stecker, n),
        (6, 'Ladepreis', preis, n),
        (7, 'Minutenpreis', minuten, n),
        (8, 'Blockiergebühr', blockier, n),
        (9, 'Mehrwertsteuer', mwst, n)
    ) AS x(kachel_sort, kachel, zaehler, nenner)
),
tage AS (SELECT monat, min(erster_tag) AS erster_tag, max(letzter_tag) AS letzter_tag FROM statuszeit GROUP BY monat)
SELECT m.monat, m.laufend, CAST(timezone('{{ tz }}', m.stichtag - INTERVAL 1 MICROSECOND) AS DATE) AS stichtag,
       t.erster_tag, t.letzter_tag, w.kachel_sort, w.kachel,
       CAST(w.zaehler AS BIGINT) AS zaehler, CAST(w.nenner AS BIGINT) AS nenner,
       round(100 * w.zaehler / nullif(w.nenner, 0), 1) AS anteil_pct,
       timezone('{{ tz }}', {{ stand() }}) AS stand   -- Ortszeit
FROM werte w JOIN monate m USING (monat)
LEFT JOIN tage t USING (monat)
