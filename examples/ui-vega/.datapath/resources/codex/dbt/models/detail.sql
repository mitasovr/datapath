{{ config(materialized='view') }}

-- The current inventory determines which history versions are visible.
with current as (
    select j.value ->> '$.id' as id, j.value ->> '$.version' as version
    from {{ ref('sessions') }} s, json_each(s.items) j
)
select c.id as thread_id, r.request_id, r.status, max(r.finished_at) as refreshed_at,
       j.value ->> '$.data.items' as items
from current c
join {{ ref('session_snapshots') }} r on r.sync = 'codex' and r.status = 'success'
join json_each(r.records) j on j.value ->> '$.stream' = 'session_history'
    and j.value ->> '$.data.id' = c.id and j.value ->> '$.data.version' = c.version
where c.version is not null
group by c.id
