{{ config(materialized='view') }}

SELECT
  'project_tasks' AS entity,
  uuid AS unique_key,
  field,
  json_quote(value) AS value,
  created_at || '/' || event_order AS version,
  event_uuid AS event_id,
  'user' AS source,
  'set' AS operation
FROM {{ ref('task_timeline') }}
