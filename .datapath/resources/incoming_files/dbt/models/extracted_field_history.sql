{{ config(materialized='view') }}

WITH ordered AS (
  SELECT
    uuid,
    created_at,
    container_uuid,
    record_uuid,
    field,
    value,
    min(rowid) OVER (PARTITION BY container_uuid) AS container_order,
    min(rowid) OVER (PARTITION BY container_uuid, record_uuid) AS row_order,
    min(rowid) OVER (PARTITION BY container_uuid, field) AS field_order
  FROM {{ ref('extracted_field_events') }}
)
SELECT
  uuid,
  created_at,
  container_uuid,
  record_uuid,
  field,
  value,
  container_order,
  row_order,
  field_order
FROM ordered
