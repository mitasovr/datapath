{{ config(materialized='view') }}

WITH ranked AS (
  SELECT
    rowid,
    uuid,
    created_at,
    file_uuid,
    field,
    value,
    row_number() OVER (
      PARTITION BY file_uuid, field
      ORDER BY created_at DESC, rowid DESC
    ) AS position
  FROM {{ ref('file_events') }}
),
current_fields AS (
  SELECT file_uuid, field, value, created_at
  FROM ranked
  WHERE position = 1
),
timeline AS (
  SELECT file_uuid, min(created_at) AS created_at, max(created_at) AS updated_at
  FROM {{ ref('file_events') }}
  GROUP BY file_uuid
)
SELECT
  timeline.file_uuid,
  max(CASE WHEN current_fields.field = 'original_name' THEN current_fields.value END) AS original_name,
  max(CASE WHEN current_fields.field = 'media_type' THEN current_fields.value END) AS media_type,
  max(CASE WHEN current_fields.field = 'stored_path' THEN current_fields.value END) AS stored_path,
  CAST(max(CASE WHEN current_fields.field = 'byte_size' THEN current_fields.value END) AS INTEGER) AS byte_size,
  max(CASE WHEN current_fields.field = 'content_sha256' THEN current_fields.value END) AS content_sha256,
  max(CASE WHEN current_fields.field = 'adoption_key' THEN current_fields.value END) AS adoption_key,
  max(CASE WHEN current_fields.field = 'source_kind' THEN current_fields.value END) AS source_kind,
  max(CASE WHEN current_fields.field = 'status' THEN current_fields.value END) AS status,
  max(CASE WHEN current_fields.field = 'error_code' THEN current_fields.value END) AS error_code,
  max(CASE WHEN current_fields.field = 'error_message' THEN current_fields.value END) AS error_message,
  CAST(max(CASE WHEN current_fields.field = 'retry_count' THEN current_fields.value END) AS INTEGER) AS retry_count,
  timeline.created_at,
  timeline.updated_at
FROM timeline
JOIN current_fields ON current_fields.file_uuid = timeline.file_uuid
GROUP BY timeline.file_uuid, timeline.created_at, timeline.updated_at
