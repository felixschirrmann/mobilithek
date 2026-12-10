-- Dashboard C – Basis Anzahl: eine Zeile je Ladepunkt mit Statusdaten und abgeschlossenem Tag ab var('dashboard_ab'),
-- mit der Zahl plausibler Ladevorgänge (Tage ohne Ladevorgang: 0). Region, Betreiber und Ladepunktart ohne Historie
-- (heutiger Wert aus dim_ladepunkt). Kein Export.
SELECT a.datum, a.master_id, a.n_ladevorgaenge AS n,
       {{ ladepunktart('d.max_power_kw') }} AS lpart,
       d.bundesland_id, d.kreis_id,
       coalesce(d.betreiber_name, 'ohne Angabe') AS betreiber
FROM {{ ref('agg_tag_ladepunkt') }} a
JOIN {{ ref('dim_ladepunkt') }} d USING (master_id)
WHERE a.ist_statusquelle AND a.tag_abgeschlossen AND a.datum >= DATE '{{ var("dashboard_ab") }}'
