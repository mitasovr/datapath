{{ config(materialized='view') }}

with events as (
    select *, rowid as seq,
           lag(uuid, 1, 'start') over (order by rowid) as expected,
           sum(cell = '0') over (order by rowid) as game
    from {{ ref('moves') }}
), numbered as (
    select *, sum(cell <> '0') over (partition by game order by seq) as ply
    from events
)
select *, case when cell = '0' then '' when ply % 2 then 'X' else 'O' end as mark
from numbered
