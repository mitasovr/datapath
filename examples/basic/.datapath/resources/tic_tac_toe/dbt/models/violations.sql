{{ config(materialized='view') }}

select t.uuid, 'Ход недоступен. Обновите поле.' as message
from {{ ref('turns') }} t
where previous <> expected
   or exists (select 1 from {{ ref('turns') }} p
              where p.game = t.game and p.cell = t.cell and p.seq < t.seq)
   or exists (select 1 from {{ ref('wins') }} w
              where w.game = t.game and w.finish < t.seq)
