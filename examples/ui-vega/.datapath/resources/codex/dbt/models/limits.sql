{{ config(materialized='view') }}

with latest as (
    select uuid from {{ ref('sync_requests') }} where feed = 'sync' order by rowid desc limit 1
), successful as (
    select rowid as seq, records, finished_at from {{ ref('session_snapshots') }}
    where sync = 'codex' and status = 'success'
), newest as (
    select * from successful order by seq desc limit 1
), boundary as (
    select j.value ->> '$.data.start_date' as day from newest n, json_each(n.records) j
    where j.value ->> '$.stream' = 'limits' limit 1
), samples as (
    select s.finished_at as stamp, j.value -> '$.data' as sample
    from successful s, json_each(s.records) j
    where j.value ->> '$.stream' = 'limits'
      and s.finished_at >= coalesce((select day from boundary), '')
    union all
    -- Every full refresh already contains the historical series.
    select j.value ->> '$.data.observed_at', j.value -> '$.data'
    from newest n, json_each(n.records) j
    where j.value ->> '$.stream' = 'usage_history'
), grouped as (
    select stamp, json_group_array(json(sample)) as windows
    from samples group by stamp order by stamp
), history as (
    select max(stamp) as stamp,
           json_group_array(json_object('at', stamp, 'rows', json(windows))) as items
    from grouped
)
select latest.uuid as request_id, coalesce(run.status,'pending') as status,
       coalesce(history.stamp,'') as refreshed_at, history.items
from latest cross join history
left join {{ ref('session_snapshots') }} run on run.request_id = latest.uuid and run.sync = 'codex'
