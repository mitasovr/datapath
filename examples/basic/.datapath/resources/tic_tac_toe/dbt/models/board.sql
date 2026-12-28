{{ config(materialized='view') }}

with cells(cell) as (
    values ('1'), ('2'), ('3'), ('4'), ('5'), ('6'), ('7'), ('8'), ('9')
), latest as (
    select uuid, game, ply from {{ ref('turns') }} order by seq desc limit 1
), current_game as (
    select coalesce(uuid, 'start') as version, coalesce(game, 0) as game,
           coalesce(ply, 0) as ply
    from (select 1) left join latest on true
)
select c.cell, g.version,
       case when w.mark is not null then 'Победил ' || w.mark
            when g.ply = 9 then 'Ничья'
            when g.ply % 2 then 'Ходит O' else 'Ходит X' end as status,
       case when t.mark is null and w.mark is null then 'yes' else 'no' end as available,
       coalesce(t.mark, '·') as symbol
from cells c cross join current_game g
left join {{ ref('turns') }} t on t.game = g.game and t.cell = c.cell
left join (select game, max(mark) as mark from {{ ref('wins') }} group by game) w on w.game = g.game
