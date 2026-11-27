{{ config(materialized='view') }}

select 'Expected JSON text for ' || field as message
from {{ ref('todo_edits') }}
where coalesce("override", '') <> 'release' and not json_valid(value_json)
union all
select 'Duplicate version for ' || row_id || '.' || field
from {{ ref('todo_field_events') }}
group by row_id, field, version
having count(*) > 1
