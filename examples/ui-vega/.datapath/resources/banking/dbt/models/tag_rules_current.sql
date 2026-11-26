{{ config(materialized='view') }}

WITH versions AS (
  SELECT uuid, created_at, rule_id, pattern, tag_id, provider_id, deleted, match_field,
    row_number() OVER (PARTITION BY rule_id ORDER BY created_at DESC, rowid DESC) AS version
  FROM {{ ref('tag_rule_events') }}
)
SELECT uuid, created_at, rule_id, pattern, tag_id, provider_id, coalesce(match_field, 'merchant') AS match_field
FROM versions
WHERE version = 1 AND deleted = '0'
