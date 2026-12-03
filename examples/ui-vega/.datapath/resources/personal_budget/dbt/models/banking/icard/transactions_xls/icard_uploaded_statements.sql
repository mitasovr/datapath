{{ config(materialized='incremental', tags=['upload']) }}

{% if 'uploader' in var('datapath_attachments', []) and not var('datapath_deploy', false) %}
WITH headers(client_details, account_holder, client_number, period, columns, subcolumns) AS (
    VALUES (
        'Client details', 'Account holder', 'Client number', 'Transaction date: % - %,',
        '["Transaction date","Type","Description","Details","Debit",null,"Credit",null]',
        '[null,null,null,null,"Amount","Currency","Amount","Currency"]'
    ), (
        -- Bulgarian headers from the original statement format.
        'Детайли за клиента', 'Титуляр на сметката', 'Клиентски номер', 'Дата на трансакцията: % - %,',
        '["Дата на трансакцията","Вид","Описание","Детайли","Дебит",null,"Кредит",null]',
        '[null,null,null,null,"Сума","Валута","Сума","Валута"]'
    )
), candidates AS (
    SELECT file ->> '$.meta.sha256' AS uuid, created_at, file,
           file -> '$.tables[0].rows' AS rows
    FROM uploader.uploaded_files
    WHERE lower(file ->> '$.meta.fileName') LIKE '%.xls'
      AND json_array_length(file, '$.tables') = 1
      AND file ->> '$.tables[0].name' = 'Worksheet'
      AND file ->> '$.tables[0].kind' = 'worksheet'
      AND file ->> '$.tables[0].visibility' = 'visible'
      AND file -> '$.tables[0].origin' = '[0,0]'
      AND file -> '$.tables[0].formulas' = '[]'
)
SELECT candidate.uuid, candidate.created_at, candidate.file
FROM candidates AS candidate
JOIN headers
  ON rows ->> '$[3][0]' = headers.client_details
 AND rows ->> '$[4][0]' = headers.account_holder
 AND rows ->> '$[5][0]' = headers.client_number
 AND rows ->> '$[7][0]' LIKE headers.period
WHERE json_array_length(rows) >= 11
  AND rows ->> '$[0][0]' = 'Transactions'
  AND nullif(trim(rows ->> '$[4][1]'), '') IS NOT NULL
  AND (
      json_type(rows, '$[5][1]') = 'integer'
      OR (
          json_type(rows, '$[5][1]') = 'real'
          AND (rows ->> '$[5][1]') - round(rows ->> '$[5][1]') = 0
      )
  )
  AND rows ->> '$[5][1]' > 0
  AND json_array_length(rows, '$[8]') = 8
  AND json_array_length(rows, '$[9]') = 8
  AND NOT EXISTS (
      SELECT 1 FROM json_each(headers.columns) AS expected
      WHERE (rows ->> ('$[8][' || expected.key || ']')) IS NOT expected.value
  )
  AND NOT EXISTS (
      SELECT 1 FROM json_each(headers.subcolumns) AS expected
      WHERE (rows ->> ('$[9][' || expected.key || ']')) IS NOT expected.value
  )
  AND NOT EXISTS (
      SELECT 1
      FROM json_each(candidate.rows) AS operation
      WHERE operation.key >= 10 AND CASE WHEN operation.type <> 'array' THEN 1 ELSE (
          json_array_length(operation.value) IS NOT 8
          OR coalesce(operation.value ->> '$[0]', '') NOT GLOB
              '[0-9][0-9].[0-9][0-9].[0-9][0-9][0-9][0-9] [0-9][0-9]:[0-9][0-9]'
          OR date(substr(operation.value ->> '$[0]', 7, 4) || '-' ||
                  substr(operation.value ->> '$[0]', 4, 2) || '-' ||
                  substr(operation.value ->> '$[0]', 1, 2), '+0 days') IS NOT
                  (substr(operation.value ->> '$[0]', 7, 4) || '-' ||
                   substr(operation.value ->> '$[0]', 4, 2) || '-' ||
                   substr(operation.value ->> '$[0]', 1, 2))
          OR substr(operation.value ->> '$[0]', 12, 2) > '23'
          OR substr(operation.value ->> '$[0]', 15, 2) > '59'
          OR nullif(trim(operation.value ->> '$[1]'), '') IS NULL
          OR ((operation.value ->> '$[4]') IS NULL) = ((operation.value ->> '$[6]') IS NULL)
          OR ((operation.value ->> '$[4]') IS NULL) <> ((operation.value ->> '$[5]') IS NULL)
          OR ((operation.value ->> '$[6]') IS NULL) <> ((operation.value ->> '$[7]') IS NULL)
          OR coalesce(json_type(operation.value, '$[4]'), 'null') NOT IN ('integer', 'real', 'null')
          OR coalesce(json_type(operation.value, '$[6]'), 'null') NOT IN ('integer', 'real', 'null')
          OR coalesce(operation.value ->> '$[5]', operation.value ->> '$[7]', '')
             NOT GLOB '[A-Za-z][A-Za-z][A-Za-z]'
      ) END
  )
{% if is_incremental() %}
  AND NOT EXISTS (SELECT 1 FROM {{ this }} AS saved WHERE saved.uuid = candidate.uuid)
{% endif %}
{% else %}
SELECT CAST(NULL AS TEXT) AS uuid, CAST(NULL AS TEXT) AS created_at, CAST(NULL AS TEXT) AS file
WHERE 0
{% endif %}
