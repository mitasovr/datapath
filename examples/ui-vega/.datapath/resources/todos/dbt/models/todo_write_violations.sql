{{ config(materialized='view') }}

SELECT event.uuid, 'Todo does not exist: ' || event.task_uuid AS message
FROM {{ ref('todo_list') }} AS event
WHERE event.task_uuid IS NOT NULL
  AND NOT EXISTS (
    SELECT 1 FROM {{ ref('todo_list') }} AS creation
    WHERE creation.uuid = event.task_uuid
      AND creation.task_uuid IS NULL
      AND creation.field = 'title'
  )
union all
select uuid, message from {{ ref('todo_edit_violations') }}
