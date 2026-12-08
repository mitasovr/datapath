{{ config(materialized='ephemeral') }}

WITH entries AS (
    SELECT uploads.upload_id, uploads.uploaded_at, entry.key + 1 AS source_row,
           (entry.value ->> '$.date') || ' ' || (entry.value ->> '$.time') AS source_date,
           entry.value ->> '$.type' AS transaction_type,
           entry.value ->> '$.description' AS description,
           CAST(NULL AS TEXT) AS details,
           entry.value ->> '$.orderedVia' AS ordered_via,
           entry.value ->> '$.exchangeRate' AS exchange_rate,
           trim(entry.value ->> '$.debit') AS debit_text,
           trim(entry.value ->> '$.credit') AS credit_text
    FROM {{ ref('icard_monthly_pdf_blocks') }} AS blocks
    JOIN {{ ref('icard_monthly_pdf_uploads') }} AS uploads ON uploads.upload_id = blocks.file_sha256
    CROSS JOIN json_each(blocks.records) AS entry
    WHERE blocks.block = 'transactions'
)
SELECT upload_id, uploaded_at, source_row, source_date, transaction_type, description,
       details, ordered_via, exchange_rate,
       CAST(replace(replace(substr(debit_text, 1, length(debit_text) - 4), ',', ''), ' ', '') AS REAL) AS debit,
       substr(debit_text, -3) AS debit_currency,
       CAST(replace(replace(substr(credit_text, 1, length(credit_text) - 4), ',', ''), ' ', '') AS REAL) AS credit,
       substr(credit_text, -3) AS credit_currency
FROM entries
