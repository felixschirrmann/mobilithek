-- Bestand je Monat (Stichtag), Quelle, Betreiber, Bundesland, Kategorie und Zugangshinweis: Ladepunkte, AC/DC, Leistung, Stecker,
-- Zu- und Abgänge gegenüber dem Vormonat (Zugänge nur bei Quellen, die im Vormonat schon geliefert haben)
WITH v AS (SELECT b.*, ma.betreiber FROM {{ ref('int_bestand') }} b JOIN {{ ref('int_master') }} ma USING (master_id)),
     monate AS (SELECT * FROM {{ ref('int_monate') }}),
     vp AS (SELECT CAST(monat + INTERVAL 1 MONTH AS DATE) AS monat, master_id, betreiber FROM v),
     basis AS (SELECT DISTINCT monat, betreiber FROM vp),       -- Betreiber war im Vormonat schon erfasst
     zu AS (SELECT v.monat, v.master_id FROM v SEMI JOIN basis USING (monat, betreiber)
            ANTI JOIN vp USING (monat, master_id)),
     ab AS (SELECT vp.monat, vp.master_id FROM vp SEMI JOIN monate USING (monat) ANTI JOIN v USING (monat, master_id)),
     alle AS (SELECT monat, master_id, 1 AS bestand, 0 AS zugang, 0 AS abgang FROM v
              UNION ALL SELECT monat, master_id, 0, 1, 0 FROM zu
              UNION ALL SELECT monat, master_id, 0, 0, 1 FROM ab)
SELECT m.monat_txt AS monat, m.stichtag, ma.betreiber AS quelle, ma.betreiber_id, ma.betreiber_name,
       coalesce(ma.bundesland, 'unbekannt') AS bundesland, ma.ladepunkt_kategorie, ma.zugang_hinweis,
       CAST(sum(a.bestand) AS INTEGER) AS ladepunkte,
       CAST(coalesce(sum(a.bestand) FILTER (WHERE ma.current_type = 'ac'), 0) AS INTEGER) AS ac,
       CAST(coalesce(sum(a.bestand) FILTER (WHERE ma.current_type = 'dc'), 0) AS INTEGER) AS dc,
       round(sum(a.bestand * coalesce(ma.max_power_kw, 0)), 1) AS leistung_kw,
       CAST(coalesce(sum(a.bestand) FILTER (WHERE list_contains(string_split(ma.connectors, ','), 'iec62196T2')), 0) AS INTEGER) AS typ2,
       CAST(coalesce(sum(a.bestand) FILTER (WHERE ma.connectors LIKE '%COMBO%'), 0) AS INTEGER) AS ccs,
       CAST(coalesce(sum(a.bestand) FILTER (WHERE list_contains(string_split(ma.connectors, ','), 'chademo')), 0) AS INTEGER) AS chademo,
       CAST(coalesce(sum(a.bestand) FILTER (WHERE list_contains(string_split(ma.connectors, ','), 'domesticF')), 0) AS INTEGER) AS schuko,
       CAST(sum(a.zugang) AS INTEGER) AS zugaenge, CAST(sum(a.abgang) AS INTEGER) AS abgaenge
FROM alle a JOIN {{ ref('int_master') }} ma USING (master_id) JOIN monate m USING (monat)
GROUP BY ALL
