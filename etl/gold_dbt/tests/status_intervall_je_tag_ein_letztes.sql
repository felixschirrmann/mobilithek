-- in den neu gerechneten Tagen: je Angebotszeile und Tag genau ein letzter Abschnitt, alle Abschnitte innerhalb des Tags
{{ config(tags=['tagesweise']) }}
SELECT datum, quelle, point_id, count(*) FILTER (WHERE letztes) AS n_letztes,
       min(von) AS von_min, max(bis) AS bis_max, bool_or(von > bis) AS verkehrt
FROM {{ ref('fct_status_intervall') }}
WHERE datum BETWEEN DATE '{{ var("iv_von") }}' AND DATE '{{ var("iv_bis") }}'
GROUP BY ALL
HAVING n_letztes <> 1 OR verkehrt
    OR von_min < timezone('{{ var("tz") }}', CAST(datum AS TIMESTAMP))
    OR bis_max > timezone('{{ var("tz") }}', CAST(datum + 1 AS TIMESTAMP))
