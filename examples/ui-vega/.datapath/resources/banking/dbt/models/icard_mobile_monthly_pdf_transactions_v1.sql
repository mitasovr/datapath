{{ config(materialized='view') }}

WITH input AS (
  SELECT imports.uuid, imports.statement_times, imports.provider_id, imports.subject_id, rows.value AS row_value
  FROM {{ ref('bank_statement_imports') }} AS imports
  JOIN json_each(imports.tables) AS rows
  WHERE imports.source_instance_id IS NOT NULL
    AND json_extract(rows.value, '$._datapath.sourceTableId') = 'icard-mobile-monthly-pdf'
), normalized AS (
  SELECT *, json_extract(row_value, '$.date') || ' ' || json_extract(row_value, '$.time') AS local_time FROM input
)
SELECT 'transactions/v1' AS contract, uuid AS id,
  json_object('source_file_sha256', json_extract(row_value, '$._datapath.sourceFileSha256'),
    'source_format_id', 'icard_mobile_monthly_pdf', 'source_format_version', '1.0.0',
    'source_table_id', 'icard-mobile-monthly-pdf', 'source_row_index', json_extract(row_value, '$._datapath.physicalRowIndex')) AS provenance,
  subject_id, provider_id,
  COALESCE((SELECT value FROM json_each(statement_times) WHERE key = local_time),
(SELECT occurred_at FROM {{ ref('bank_statement_sofia_times') }}
    WHERE source_time = local_time)) AS occurred_at,
  CAST(json_extract(row_value, '$.credit') AS REAL) - CAST(json_extract(row_value, '$.debit') AS REAL) AS value,
  CASE WHEN substr(json_extract(row_value, '$.debit'), -3)=substr(json_extract(row_value, '$.credit'), -3) THEN substr(json_extract(row_value, '$.credit'), -3) END AS currency,
  uuid || ':' || json_extract(row_value, '$._datapath.physicalRowIndex') AS unique_key,
  json_extract(row_value, '$.type') AS transaction_type,
  json_extract(row_value, '$.description') AS description
FROM normalized
