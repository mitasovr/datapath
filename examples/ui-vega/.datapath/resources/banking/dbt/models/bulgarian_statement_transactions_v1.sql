{{ config(materialized='view') }}

WITH source_rows AS (
  SELECT
    imports.uuid, imports.statement_times,
    imports.subject_id,
    imports.provider_id,
    rows.value AS row_value,
    trim(substr(json_extract(rows.value, '$.details'), 1,
      CASE WHEN instr(json_extract(rows.value, '$.details'), ',') > 0
        THEN instr(json_extract(rows.value, '$.details'), ',') - 1
        ELSE length(json_extract(rows.value, '$.details')) END
    )) AS bank_reference,
    replace(json_extract(rows.value, '$.description'), char(160), ' ') AS normalized_description
  FROM {{ ref('bank_statement_imports') }} AS imports
  JOIN json_each(imports.tables) AS rows
  WHERE imports.source_instance_id IS NOT NULL
    AND imports.provider_id IS NOT NULL
    AND imports.subject_id IS NOT NULL
    AND (json_type(rows.value, '$.debit') IN ('integer', 'real')
      OR json_type(rows.value, '$.credit') IN ('integer', 'real'))
), merchant_candidates AS (
  SELECT
    *,
    CASE WHEN substr(normalized_description, 1, 6) GLOB '[*][0-9][0-9][0-9][0-9],'
      THEN ltrim(substr(normalized_description, 7), ' ' || char(9) || char(10) || char(13))
      ELSE normalized_description END AS description_after_card
  FROM source_rows
), merchant_names AS (
  SELECT *, trim(CASE WHEN instr(description_after_card, ',') > 0 AND substr(description_after_card, -1) <> ','
    THEN substr(description_after_card, 1, length(description_after_card) - (
      SELECT length(value) + 1 FROM json_each(
        '[' || replace(json_quote(description_after_card), ',', '","') || ']'
      ) ORDER BY cast(key AS INTEGER) DESC LIMIT 1
    )) ELSE description_after_card END) AS merchant_segment
  FROM merchant_candidates
)
SELECT
  'transactions/v1' AS contract,
  uuid AS id,
  json_object(
    'source_file_sha256', json_extract(row_value, '$._datapath.sourceFileSha256'),
    'source_format_id', 'bulgarian_debit_credit_statement_xls',
    'source_format_version', '1.0.0',
    'source_table_id', json_extract(row_value, '$._datapath.sourceTableId'),
    'source_row_index', json_extract(row_value, '$._datapath.physicalRowIndex')
  ) AS provenance,
  subject_id,
  provider_id,
  COALESCE((SELECT value FROM json_each(statement_times) WHERE key = json_extract(row_value, '$.occurredAt')),
(SELECT occurred_at FROM {{ ref('bank_statement_sofia_times') }}
    WHERE source_time = json_extract(row_value, '$.occurredAt'))) AS occurred_at,
  CASE
    WHEN json_type(row_value, '$.debit') IS NOT NULL
      THEN -CAST(json_extract(row_value, '$.debit') AS REAL)
    ELSE CAST(json_extract(row_value, '$.credit') AS REAL)
  END AS value,
  COALESCE(
    json_extract(row_value, '$.debitCurrency'),
    json_extract(row_value, '$.creditCurrency')
  ) AS currency,
  lower(hex(CAST(
    json_extract(row_value, '$.occurredAt') || '|' ||
    COALESCE(json_extract(row_value, '$.debit'), '') || '|' ||
    COALESCE(json_extract(row_value, '$.credit'), '') || '|' ||
    COALESCE(json_extract(row_value, '$.debitCurrency'), json_extract(row_value, '$.creditCurrency')) || '|' ||
    lower(trim(json_extract(row_value, '$.description'))) || '|' ||
    lower(trim(json_extract(row_value, '$.details'))) || '|' ||
    json_extract(row_value, '$._datapath.physicalRowIndex')
    AS BLOB
  ))) AS unique_key,
  CASE WHEN provider_id = 'icard'
    AND bank_reference NOT GLOB '*[^A-Z0-9]*'
    AND (
      (length(bank_reference) = 16 AND substr(bank_reference, 1, 5) IN
        ('CAPOS', 'CACNP', 'CAATM', 'CARFD', 'MTIPS', 'MTIPR', 'MTBTR'))
      OR (length(bank_reference) = 16 AND substr(bank_reference, 1, 6) IN
        ('MTSPPS', 'MTSPUS'))
      OR (length(bank_reference) = 15 AND substr(bank_reference, 1, 5) = 'MTBTS')
    )
    THEN bank_reference ELSE NULL
  END AS source_unique_key,
  json_extract(row_value, '$.transactionType') AS transaction_type,
  json_extract(row_value, '$.description') AS description,
  json_extract(row_value, '$.details') AS details,
  CASE
    WHEN lower(json_extract(row_value, '$.transactionType')) NOT LIKE '%transfer%'
    THEN nullif(merchant_segment, '')
    ELSE NULL
  END AS merchant,
  NULL AS account_hint,
  NULL AS card_hint
FROM merchant_names
