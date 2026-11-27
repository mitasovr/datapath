{{ config(materialized='view') }}

WITH ranked_fields AS (
  SELECT
    coalesce(task_uuid, uuid) AS task_uuid,
    field,
    value,
    row_number() OVER (
      PARTITION BY coalesce(task_uuid, uuid), field
      ORDER BY created_at DESC, rowid DESC
    ) AS position
  FROM {{ ref('todo_list') }}
),
current_fields AS (
  SELECT task_uuid, field, value
  FROM ranked_fields
  WHERE position = 1
),
pivoted AS (
  SELECT
    task_uuid AS uuid,
    max(CASE WHEN field = 'title' THEN value END) AS title,
    CASE max(CASE WHEN field = 'done' THEN value END)
      WHEN '1' THEN 1
      ELSE 0
    END AS done,
    CASE max(CASE WHEN field = 'deleted' THEN value END)
      WHEN '1' THEN 1
      ELSE 0
    END AS deleted
  FROM current_fields
  GROUP BY task_uuid
),
timeline AS (
  SELECT
    coalesce(task_uuid, uuid) AS task_uuid,
    min(created_at) AS created_at,
    max(created_at) AS updated_at
  FROM {{ ref('todo_list') }}
  GROUP BY coalesce(task_uuid, uuid)
)
SELECT
  pivoted.uuid,
  pivoted.title,
  pivoted.done,
  pivoted.deleted,
  timeline.created_at,
  timeline.updated_at
FROM pivoted
JOIN timeline ON timeline.task_uuid = pivoted.uuid
WHERE pivoted.title IS NOT NULL
