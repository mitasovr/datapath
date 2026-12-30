{{ config(materialized='ephemeral') }}

WITH transaction_rows AS (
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
), details_boundaries AS (
    SELECT *, instr(details, ',') AS separator
    FROM transaction_rows
), candidates AS (
    SELECT *,
           trim(substr(details, 1, separator - 1), char(9, 10, 13, 32, 160)) AS reference,
           trim(substr(details, separator + 1), char(9, 10, 13, 32, 160)) AS detail_tail,
           CASE WHEN transaction_type = 'Utility Bills'
                THEN '[' || replace(json_quote(CAST(details AS TEXT)), ',', '","') || ']'
           END AS detail_parts
    FROM details_boundaries
)
SELECT *,
       CASE
           WHEN separator > 0 AND detail_tail <> ''
            AND reference NOT GLOB '*[^A-Z0-9]*'
            AND (
                reference GLOB '[A-Z][A-Z][A-Z][A-Z][A-Z][0-9][A-Z0-9]*'
                OR reference GLOB '[A-Z][A-Z][A-Z][A-Z][A-Z][A-Z][0-9][A-Z0-9]*'
            )
            AND (
                detail_parts IS NULL
                OR (
                    json_array_length(detail_parts) = 4
                    AND trim(detail_parts ->> '$[1]', char(9, 10, 13, 32, 160)) <> ''
                    AND NOT EXISTS (
                        SELECT 1
                        FROM (
                            SELECT ltrim(trim(value, char(9, 10, 13, 32, 160)), '+-') AS amount
                            FROM json_each(detail_parts)
                            WHERE key IN (2, 3)
                        )
                        WHERE amount NOT GLOB '[0-9]*.[0-9][0-9] [A-Z][A-Z][A-Z]'
                           OR substr(amount, 1, length(amount) - 7) GLOB '*[^0-9]*'
                    )
                )
            )
           THEN reference
       END AS source_unique_key
FROM candidates
