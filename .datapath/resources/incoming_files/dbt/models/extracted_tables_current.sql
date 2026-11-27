{{ config(materialized='view') }}

WITH fields AS (
  SELECT container_uuid, count(DISTINCT field) AS field_count
  FROM {{ ref('extracted_fields_current') }}
  GROUP BY container_uuid
)
SELECT
  rows.container_uuid,
  min(rows.container_order) AS container_order,
  min(rows.created_at) AS created_at,
  max(rows.updated_at) AS updated_at,
  count(*) AS visible_row_count,
  coalesce(fields.field_count, 0) AS field_count
FROM {{ ref('extracted_rows_current') }} rows
LEFT JOIN fields ON fields.container_uuid = rows.container_uuid
GROUP BY rows.container_uuid, fields.field_count
