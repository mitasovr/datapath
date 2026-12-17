{{ config(materialized='view') }}

select period, seats
from {{ ref('selection_events') }}
order by rowid desc
limit 1
