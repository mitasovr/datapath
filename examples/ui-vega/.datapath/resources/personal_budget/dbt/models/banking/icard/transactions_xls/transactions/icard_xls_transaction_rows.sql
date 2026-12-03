{{ config(materialized='ephemeral') }}

SELECT uploads.uuid AS upload_id,
       uploads.created_at AS uploaded_at,
       entry.key + 1 AS source_row,
       entry.value ->> '$[0]' AS source_date,
       entry.value ->> '$[1]' AS transaction_type,
       entry.value ->> '$[2]' AS description,
       entry.value ->> '$[3]' AS details,
       entry.value ->> '$[4]' AS debit,
       entry.value ->> '$[5]' AS debit_currency,
       entry.value ->> '$[6]' AS credit,
       entry.value ->> '$[7]' AS credit_currency
FROM {{ ref('icard_uploaded_statements') }} AS uploads,
     json_each(uploads.file, '$.tables[0].rows') AS entry
WHERE entry.key >= 10
