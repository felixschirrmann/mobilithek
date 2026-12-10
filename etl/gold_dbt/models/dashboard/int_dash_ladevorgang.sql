-- Dashboard C – Basis Dauer: eine Zeile je plausiblem Ladevorgang mit Beginn an einem abgeschlossenen Tag ab
-- var('dashboard_ab'). Region, Betreiber und Ladepunktart wie int_dash_ladetag. Kein Export.
SELECT l.datum, l.master_id, l.dauer_min,
       {{ ladepunktart('d.max_power_kw') }} AS lpart,
       d.bundesland_id, d.kreis_id,
       coalesce(d.betreiber_name, 'ohne Angabe') AS betreiber
FROM {{ ref('fct_ladevorgang') }} l
JOIN {{ ref('dim_ladepunkt') }} d USING (master_id)
WHERE l.ist_statusquelle AND l.plausibel AND l.datum >= DATE '{{ var("dashboard_ab") }}'
  AND l.datum < CAST(timezone('{{ var("tz") }}', {{ stand() }}) AS DATE)
