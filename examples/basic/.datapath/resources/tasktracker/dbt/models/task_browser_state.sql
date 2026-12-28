{{ config(materialized='view') }}

WITH ranked AS (
  SELECT *, row_number() OVER (
    PARTITION BY unique_key, field ORDER BY version DESC, event_id DESC
  ) AS rank
  FROM {{ ref('task_browser_events') }}
)
SELECT entity, unique_key, field, value, value AS overall_value,
       event_id AS overall_event_id, operation AS overall_operation,
       NULL AS automatic_value, NULL AS automatic_event_id,
       NULL AS user_event_id, NULL AS user_version,
       0 AS is_overridden, 0 AS priority
FROM ranked
WHERE rank = 1
