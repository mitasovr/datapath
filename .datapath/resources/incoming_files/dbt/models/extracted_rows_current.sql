{{ config(materialized='view') }}

WITH ranked AS (
  SELECT
    rowid,
    created_at,
    container_uuid,
    record_uuid,
    field,
    value,
    row_number() OVER (
      PARTITION BY container_uuid, record_uuid, field
      ORDER BY created_at DESC, rowid DESC
    ) AS position
  FROM {{ ref('extracted_field_events') }}
),
current_fields AS (
  SELECT container_uuid, record_uuid, field, value
  FROM ranked
  WHERE position = 1
),
deleted AS (
  SELECT container_uuid, record_uuid, value
  FROM current_fields
  WHERE field = 'deleted'
),
timeline AS (
  SELECT
    container_uuid,
    record_uuid,
    min(rowid) AS row_order,
    min(rowid) OVER (PARTITION BY container_uuid) AS container_order,
    min(created_at) AS created_at,
    max(created_at) AS updated_at
  FROM {{ ref('extracted_field_events') }}
  GROUP BY container_uuid, record_uuid
)
SELECT
  timeline.container_uuid,
  timeline.record_uuid,
  timeline.container_order,
  timeline.row_order,
  timeline.created_at,
  timeline.updated_at
FROM timeline
LEFT JOIN deleted
  ON deleted.container_uuid = timeline.container_uuid
 AND deleted.record_uuid = timeline.record_uuid
WHERE coalesce(deleted.value, '0') <> '1'
