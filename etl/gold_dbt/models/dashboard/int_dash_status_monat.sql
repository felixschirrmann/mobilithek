-- Dashboard B – Basis: eine Zeile je Monat, Ladepunkt im Bestand und Tageszeit aus int_dash_monat_lp, mit
-- Ladepunktart, Region und Betreiber ohne Historie (heutiger Wert aus dim_ladepunkt). Regeln siehe dash_status.
-- fenster = Länge der Tageszeit über alle Ladepunkt-Tage (s); f/bl/ab = Sekunden frei/belegt/außer Betrieb;
-- pf/pbl/pab = Summe der Tagesanteile an der Tageszeit. Ephemeral: wird als CTE eingesetzt, nicht gespeichert.
{{ config(materialized='ephemeral') }}
SELECT m.monat, m.laufend, m.erster_tag, m.letzter_tag, m.n_tage, m.n,
       {{ ladepunktart('d.max_power_kw') }} AS lpart,
       coalesce(d.bundesland_id, 'ohne Angabe') AS bundesland_id, coalesce(d.bundesland, 'ohne Angabe') AS bundesland,
       coalesce(d.kreis_id, 'ohne Angabe') AS kreis_id, coalesce(d.kreis, 'ohne Angabe') AS kreis,
       x.*
FROM {{ ref('int_dash_monat_lp') }} m
JOIN {{ ref('dim_ladepunkt') }} d USING (master_id),
LATERAL (VALUES
    ('24 h',             m.fenster_s,                m.f,          m.bl,           m.ab,           m.pf,  m.pbl,  m.pab),
    ('Tag (6–18 Uhr)',   43200.0 * m.n,              m.f6,         m.bl6,          m.ab6,          m.pf6, m.pbl6, m.pab6),
    ('Nacht (18–6 Uhr)', m.fenster_s - 43200.0 * m.n, m.f - m.f6, m.bl - m.bl6,  m.ab - m.ab6,  m.pfn, m.pbln, m.pabn)
) AS x(tageszeit, fenster, f, bl, ab, pf, pbl, pab)
WHERE m.n > 0
