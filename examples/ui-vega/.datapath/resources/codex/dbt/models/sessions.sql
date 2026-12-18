{{ config(materialized='view') }}

with recursive latest as (
    select uuid from {{ ref('sync_requests') }} where feed in ('sessions','all') order by rowid desc limit 1
), successful as (
    select records, finished_at from {{ ref('session_snapshots') }}
    where sync = 'local_codex' and status = 'success' order by rowid desc limit 1
), paths(item, folder) as (
    select t.value, rtrim(replace(json_extract(t.value, '$.cwd'), char(92), '/'), '/')
    from successful, json_each(successful.records) t
    where case when json_valid(json_extract(t.value, '$.source'))
        then json_type(json_extract(t.value, '$.source'), '$.subagent') is null else 1 end
    union all
    select item, substr(folder, instr(folder, '/') + 1) from paths where instr(folder, '/') > 0
), visible as (
    select json_group_array(json_object(
        'id', json_extract(item, '$.id'),
        'name', nullif(trim(json_extract(item, '$.name')), ''),
        'archived', json_extract(item, '$.archived'),
        'created_at', json_extract(item, '$.created_at_ms'),
        'updated_at', json_extract(item, '$.updated_at_ms'),
        'project', folder
    )) as items from paths where instr(folder, '/') = 0
)
select latest.uuid as request_id, coalesce(run.status,'pending') as status,
       coalesce((select finished_at from successful), '') as refreshed_at, visible.items
from latest cross join visible
left join {{ ref('session_snapshots') }} run on run.request_id = latest.uuid and run.sync = 'local_codex'
