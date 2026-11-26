{{ config(materialized='view') }}

WITH ranked AS (
  SELECT
    uuid,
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
  SELECT *
  FROM ranked
  WHERE position = 1
),
deleted AS (
  SELECT container_uuid, record_uuid, value
  FROM current_fields
  WHERE field = 'deleted'
),
ordering AS (
  SELECT
    container_uuid,
    record_uuid,
    min(rowid) OVER (PARTITION BY container_uuid) AS container_order,
    min(rowid) OVER (PARTITION BY container_uuid, record_uuid) AS row_order,
    min(rowid) OVER (PARTITION BY container_uuid, field) AS field_order,
    field
  FROM {{ ref('extracted_field_events') }}
)
SELECT
  ranked.uuid,
  ranked.created_at AS updated_at,
  ranked.container_uuid,
  ranked.record_uuid,
  ranked.field,
  ranked.value,
  min(ordering.container_order) AS container_order,
  min(ordering.row_order) AS row_order,
  min(ordering.field_order) AS field_order
FROM current_fields ranked
JOIN ordering
  ON ordering.container_uuid = ranked.container_uuid
 AND ordering.record_uuid = ranked.record_uuid
 AND ordering.field = ranked.field
LEFT JOIN deleted
  ON deleted.container_uuid = ranked.container_uuid
 AND deleted.record_uuid = ranked.record_uuid
WHERE ranked.field <> 'deleted'
  AND coalesce(deleted.value, '0') <> '1'
GROUP BY
  ranked.uuid,
  ranked.created_at,
  ranked.container_uuid,
  ranked.record_uuid,
  ranked.field,
  ranked.value
