-- in den neu gerechneten Tagen: je Tag und Angebotszeile eine Zeile in agg_tag_ladepunkt
{{ config(tags=['tagesweise']) }}
SELECT datum, quelle, point_id, count(*) AS n
FROM {{ ref('agg_tag_ladepunkt') }}
WHERE datum BETWEEN DATE '{{ var("av_von") }}' AND DATE '{{ var("av_bis") }}'
GROUP BY ALL
HAVING n > 1
