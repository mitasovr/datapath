{{ config(materialized='view') }}

with latest as (
    select uuid from {{ ref('sync_requests') }} where feed = 'sync' order by rowid desc limit 1
), successful as (
    select records, finished_at from {{ ref('session_snapshots') }}
    where sync = 'codex' and status = 'success' order by rowid desc limit 1
), visible as (
    select json_group_array(json(j.value -> '$.data')) as items
    from successful, json_each(successful.records) j where j.value ->> '$.stream' = 'sessions'
)
select latest.uuid as request_id, coalesce(run.status,'pending') as status,
       coalesce((select finished_at from successful), '') as refreshed_at, visible.items
from latest cross join visible
left join {{ ref('session_snapshots') }} run on run.request_id = latest.uuid and run.sync = 'codex'
