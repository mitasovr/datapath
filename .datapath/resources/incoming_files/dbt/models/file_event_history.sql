{{ config(materialized='view') }}

SELECT
  uuid,
  created_at,
  file_uuid,
  field,
  value
FROM {{ ref('file_events') }}
