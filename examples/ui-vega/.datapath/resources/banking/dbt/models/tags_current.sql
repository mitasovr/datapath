{{ config(materialized='view') }}

WITH versions AS (
  SELECT tag_id, field, value,
    row_number() OVER (PARTITION BY tag_id, field ORDER BY created_at DESC, rowid DESC) AS version
  FROM {{ ref('tag_events') }}
)
SELECT tag_id,
  max(CASE WHEN field = 'name' THEN value END) AS name,
  max(CASE WHEN field = 'tag_kind' THEN value END) AS tag_kind
FROM versions
WHERE version = 1
GROUP BY tag_id
HAVING name IS NOT NULL AND tag_kind IS NOT NULL
  AND coalesce(max(CASE WHEN field = 'deleted' THEN value END), '0') = '0'
