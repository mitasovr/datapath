{{ config(materialized='view') }}

WITH versions AS (
  SELECT uuid, created_at, link_id, child_tag_id, parent_tag_id, deleted,
    row_number() OVER (PARTITION BY link_id ORDER BY created_at DESC, rowid DESC) AS version
  FROM {{ ref('tag_link_events') }}
)
SELECT v.uuid, v.created_at, v.link_id, v.child_tag_id, v.parent_tag_id,
  child.name AS child_name, parent.name AS parent_name
FROM versions v
LEFT JOIN {{ ref('tags_current') }} child ON child.tag_id = v.child_tag_id
LEFT JOIN {{ ref('tags_current') }} parent ON parent.tag_id = v.parent_tag_id
WHERE version = 1 AND deleted = '0'
