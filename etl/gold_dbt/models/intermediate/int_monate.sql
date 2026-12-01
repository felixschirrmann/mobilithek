-- Monate vom ersten Stammdatenstand bis zum Stand; Stichtag = Monatsende, im laufenden Monat der Stand
WITH r AS (SELECT CAST(m AS DATE) AS monat FROM range(
             date_trunc('month', (SELECT min(timezone('{{ var("tz") }}', gueltig_von)) FROM {{ ref('stg_silver_ladepunkt') }})),
             date_trunc('month', timezone('{{ var("tz") }}', {{ stand() }})) + INTERVAL 1 MONTH, INTERVAL 1 MONTH) t(m))
SELECT monat, strftime(monat, '%Y-%m') AS monat_txt,
       least(timezone('{{ var("tz") }}', CAST(monat + INTERVAL 1 MONTH AS TIMESTAMP)), {{ stand() }}) AS stichtag
FROM r
