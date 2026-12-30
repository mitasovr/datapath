{{ config(materialized='view') }}

with lines(line) as (
    values ('123'), ('456'), ('789'), ('147'), ('258'), ('369'), ('159'), ('357')
)
select game, mark, line, max(seq) as finish
from {{ ref('turns') }} join lines on instr(line, cell) > 0
group by game, mark, line
having count(distinct cell) = 3
