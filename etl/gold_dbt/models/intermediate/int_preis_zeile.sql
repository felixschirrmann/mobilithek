-- Preiszeilen aus Silver (dyn und stat) mit Tageszeitfenster als TIME.
-- Blockiergebühr (SCHEMA.md 4.7): Das AFIR-Profil hat dafür kein eigenes Feld; empfohlen ist ein Minutenpreis mit
-- Hinweistext (additionalInformation). Daher:
--   ab_min: from_minute, sonst die Minutenzahl aus dem Hinweistext ("erst nach 240 Minuten", "ab 120min")
--   bezug:  Ladeende ("nach Ladeende", "nach Ende des Ladevorgangs"), ohne Laden ("nicht lädt"), sonst Ladebeginn
SELECT quelle, betreiber, point_id, gueltig_ab, price_type, value, from_minute,
       coalesce(from_minute, CASE WHEN price_type = 'pricePerMinute'
                                  THEN try_cast(regexp_extract(lower(price_note), '(nach|ab) (\d+) ?min', 2) AS INTEGER)
                             END) AS ab_min,
       CASE WHEN price_type <> 'pricePerMinute' OR price_note IS NULL THEN 'Ladebeginn'
            WHEN regexp_matches(lower(price_note), 'ladeende|ende des ladevorgang') THEN 'Ladeende'
            WHEN regexp_matches(lower(price_note), 'nicht l(ä|ae)dt|ohne (zu )?laden') THEN 'ohne Laden'
            ELSE 'Ladebeginn' END AS bezug,
       valid_from, valid_to,
       time_from IS NOT NULL AS tageszeit,
       try_cast(left(time_from, 8) AS TIME) AS tf, try_cast(left(time_to, 8) AS TIME) AS tt
FROM {{ ref('stg_silver_preise') }}
