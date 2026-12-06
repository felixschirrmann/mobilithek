-- in den neu gerechneten Tagen: je Stunde, Kategorie und Zugangshinweis eine Zeile in agg_stunde,
-- und keine Stunde hat mehr erfasste Zeit, als die Statusquellen darin haben können
{{ config(tags=['tagesweise']) }}
SELECT datum, stunde_beginn, ladepunkt_kategorie, zugang_hinweis, count(*) AS n, max(erfasst_s / n_ladepunkte) AS s_je_lp
FROM {{ ref('agg_stunde') }}
WHERE datum BETWEEN DATE '{{ var("av_von") }}' AND DATE '{{ var("av_bis") }}'
GROUP BY ALL
HAVING n > 1 OR s_je_lp > 3600.001
