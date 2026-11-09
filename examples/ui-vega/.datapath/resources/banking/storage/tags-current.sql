WITH versions AS (
  SELECT tag_id, field, value,
    row_number() OVER (PARTITION BY tag_id, field ORDER BY created_at DESC, rowid DESC) AS version
  FROM tag_events
), tags AS (
  SELECT tag_id,
    max(CASE WHEN field = 'name' THEN value END) AS name,
    max(CASE WHEN field = 'tag_kind' THEN value END) AS tag_kind,
    max(CASE WHEN field = 'deleted' THEN value END) AS deleted
  FROM versions
  WHERE version = 1
  GROUP BY tag_id
)
SELECT tag_id, name, tag_kind
FROM tags
WHERE name IS NOT NULL AND tag_kind IS NOT NULL AND coalesce(deleted, '0') = '0'
