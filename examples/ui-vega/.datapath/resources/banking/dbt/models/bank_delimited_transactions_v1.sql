{{ config(materialized='view') }}

SELECT contract, id,
  json_set(provenance, '$.source_format_id', 'bank_delimited_transactions') AS provenance,
  subject_id, provider_id, occurred_at, value, currency, unique_key, source_unique_key,
  transaction_type, description, details, merchant, account_hint, card_hint
FROM {{ ref('bulgarian_statement_transactions_v1') }}
WHERE json_extract(provenance, '$.source_table_id') = 'table_0'
