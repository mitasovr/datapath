{{ config(materialized='view') }}

with latest as (
    select uuid, case when feed = 'all' then uuid || ':limits' else uuid end as job
    from {{ ref('sync_requests') }} where feed in ('limits','all') order by rowid desc limit 1
), successful as (
    select rowid as seq, records, finished_at from {{ ref('limit_snapshots') }}
    where sync = 'codex_limits' and status = 'success'
), newest as (
    select * from successful order by seq desc limit 1
), samples as (
    -- Plain records predate the two-stream catalog. Keep their observation times.
    select s.finished_at as stamp, coalesce(j.value -> '$.data', j.value) as sample
    from successful s, json_each(s.records) j
    where coalesce(j.value ->> '$.stream', 'limits') = 'limits'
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
left join {{ ref('limit_snapshots') }} run on run.request_id = latest.job and run.sync = 'codex_limits'
