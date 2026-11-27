{{ config(materialized='view') }}

select json_array('form', uuid) as event_id,
       coalesce(task_uuid, uuid) as row_id,
       field, created_at as version,
       case when field in ('done', 'deleted') and value = '1' then '1'
            else json_quote(value) end as value_json,
       null as "override", 'todo_action' as source
from {{ ref('todo_list') }}
union all
select json_array('edit', uuid), row_id, field, version, value_json, "override", source
from {{ ref('todo_edits') }}
