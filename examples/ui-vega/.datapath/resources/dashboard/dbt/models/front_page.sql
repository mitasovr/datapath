{{ config(materialized='view') }}

with latest as (
    select uuid from {{ ref('sync_requests') }} order by rowid desc limit 1
), successful as (
    select rowid as seq, finished_at, row_number() over (order by rowid desc) as age
    from {{ ref('airbyte_runs') }}
    where sync = 'front_page' and status = 'success'
), snapshot as (
    select records, finished_at from {{ ref('airbyte_runs') }}
    where rowid = (select seq from successful where age = 1)
), appearances as (
    select s.age, json_extract(story.value, '$.objectID') as id
    from successful s join {{ ref('airbyte_runs') }} r on r.rowid = s.seq,
         json_each(r.records) as story
), ranked as (
    select id, age, row_number() over (partition by id order by age) as occurrence
    from appearances
), arrivals as (
    -- The two counters match only until the first missed successful load.
    select id, max(age) as loads_present
    from ranked where age = occurrence
    group by id
), ordered as (
    select json_set(story.value, '$.is_new',
        a.loads_present = 1 and exists (select 1 from successful where age = 2),
        '$.loaded_at', batch.finished_at
    ) as item
    from snapshot, json_each(snapshot.records) as story
    join arrivals a on a.id = json_extract(story.value, '$.objectID')
    join successful batch on batch.age = a.loads_present
    order by a.loads_present, julianday(json_extract(story.value, '$.created_at')) desc, story.key
)
select latest.uuid as request_id, coalesce(r.status, 'pending') as status,
       (select json_group_array(json(item)) from ordered) as stories,
       coalesce(snapshot.finished_at, '') as refreshed_at
from latest
left join {{ ref('airbyte_runs') }} r on r.request_id = latest.uuid
left join snapshot on true
