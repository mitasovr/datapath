{{ config(materialized='view') }}

SELECT
  json_extract(payload_json, '$.contract') AS contract,
  json_extract(payload_json, '$.id') AS id,
  json_extract(payload_json, '$.provenance') AS provenance,
  subject_id, provider_id, occurred_at, value, currency, unique_key,
  json_extract(payload_json, '$.source_unique_key') AS source_unique_key,
  json_extract(payload_json, '$.transaction_type') AS transaction_type,
  json_extract(payload_json, '$.description') AS description,
  json_extract(payload_json, '$.details') AS details,
  merchant,
  json_extract(payload_json, '$.account_hint') AS account_hint,
  json_extract(payload_json, '$.card_hint') AS card_hint
FROM {{ source('publication', 'published_transactions') }}
