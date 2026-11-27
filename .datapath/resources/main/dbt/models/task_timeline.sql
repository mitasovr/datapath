{{ config(materialized='view') }}

SELECT
  uuid AS event_uuid,
  coalesce(task_uuid, uuid) AS uuid,
  'DP-' || upper(substr(coalesce(task_uuid, uuid), 1, 5)) AS task_id,
  created_at,
  printf('%020d', rowid) AS event_order,
  field,
  value
FROM {{ ref('task_events') }}
