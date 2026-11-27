{{ config(materialized='view') }}

with duplicate_versions as (
    select row_id, field, version
    from {{ ref('todo_field_events') }}
    group by row_id, field, version
    having count(*) > 1
)
select uuid, 'Expected JSON text for ' || field as message
from {{ ref('todo_edits') }}
where coalesce("override", '') <> 'release' and not json_valid(value_json)
union all
select json_extract(event.event_id, '$[1]') as uuid,
       'Duplicate version for ' || event.row_id || '.' || event.field as message
from {{ ref('todo_field_events') }} as event
join duplicate_versions using (row_id, field, version)
