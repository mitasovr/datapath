{{ config(materialized='view') }}

with ranked as (
 select coalesce(entity_uuid, uuid) as task_id, field, value,
 min(rowid) over(partition by coalesce(entity_uuid, uuid)) as position_id,
 row_number() over(partition by coalesce(entity_uuid, uuid), field order by rowid desc) as rn
 from {{ ref('task_events') }}
)
select task_id, max(case when field='title' then value end) as title,
 max(case when field='done' and value='1' then 1 else 0 end) as done
from ranked where rn=1
group by task_id having title is not null
order by position_id desc
