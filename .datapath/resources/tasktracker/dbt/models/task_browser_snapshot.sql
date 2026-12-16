{{ config(materialized='view') }}

SELECT unique_key AS uuid,
       'DP-' || upper(substr(unique_key, 1, 5)) AS task_id,
       max(CASE WHEN field = 'title' THEN json_extract(value, '$') END) AS title,
       coalesce(max(CASE WHEN field = 'status' THEN json_extract(value, '$') END), 'not_started') AS status,
       max(CASE WHEN field = 'description' THEN json_extract(value, '$') END) AS description,
       max(CASE WHEN field = 'related_uuid' THEN json_extract(value, '$') END) AS related_uuid,
       max(CASE WHEN field = 'parent_uuid' THEN json_extract(value, '$') END) AS parent_uuid,
       max(CASE WHEN field = 'planned_start' THEN json_extract(value, '$') END) AS planned_start,
       max(CASE WHEN field = 'planned_end' THEN json_extract(value, '$') END) AS planned_end,
       max(CASE WHEN field = 'source' THEN json_extract(value, '$') END) AS source,
       max(CASE WHEN field = 'deleted' THEN json_extract(value, '$') END) AS deleted,
       max(CASE WHEN field = 'kind' THEN json_extract(value, '$') END) AS kind,
       max(CASE WHEN field = 'order_key' THEN json_extract(value, '$') END) AS order_key
FROM {{ ref('task_browser_state') }}
GROUP BY unique_key
