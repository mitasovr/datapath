{{ config(materialized='view') }}

with latest as (
    select uuid from {{ ref('sync_requests') }} order by rowid desc limit 1
), successful as (
    select rowid as seq, records, finished_at from {{ ref('airbyte_runs') }}
    where sync = 'front_page' and status = 'success'
    order by rowid desc limit 2
), snapshot as (
    select * from successful order by seq desc limit 1
), previous as (
    select records from successful order by seq desc limit 1 offset 1
), ordered as (
    select json_set(story.value, '$.is_new',
        exists (select 1 from previous) and not exists (
            select 1 from previous, json_each(previous.records) as old
            where json_extract(old.value, '$.objectID') = json_extract(story.value, '$.objectID')
        )
    ) as item
    from snapshot, json_each(snapshot.records) as story
    order by julianday(json_extract(story.value, '$.created_at')) desc, story.key
)
select latest.uuid as request_id, coalesce(r.status, 'pending') as status,
       (select json_group_array(json(item)) from ordered) as stories,
       coalesce(snapshot.finished_at, '') as refreshed_at
from latest
left join {{ ref('airbyte_runs') }} r on r.request_id = latest.uuid
left join snapshot on true
